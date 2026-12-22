"""Resource visibility. Reservations are not a provider account balance.

Metering GETs do not start Actors or search requests. Only whitelisted numeric
account/plan fields are stored; credentials and personal profile are discarded.
"""
import html
import logging
import time
import math
import calendar
import sqlite3
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
from config import Config
from database import connect
from provider_state import read, write, used, claim_window

log = logging.getLogger(__name__)


def apify_auxiliary_capacity(conn, account: dict, now=None) -> dict:
    """Read-only explanation of the existing auxiliary budget protection.

    The calendar-month and account-cycle protections are separate constraints,
    not charges to add together. This report neither reserves nor authorizes a
    run; authentication, phase guards and a subsequent atomic reservation apply.
    """
    from apify_costs import spent_micro, unmetered_micro
    now = now or datetime.now(timezone.utc)
    try:
        checked = account['checked']
        included, spent = account['included_monthly_usd'], account['usage_usd']
        numbers = (checked, included, spent, Config.APIFY_MONTHLY_LIMIT_USD,
                   Config.APIFY_DISCOVERY_CAP_USD, Config.APIFY_DETAILS_CAP_USD)
        if any(isinstance(v, bool) or not isinstance(v, (int, float))
               or not math.isfinite(v) or v < 0 for v in numbers):
            raise ValueError('invalid account/config numbers')
        raw_end = account['usage_cycle']['endAt']
        if not isinstance(raw_end, str):
            raise ValueError('invalid account cycle')
        end = datetime.fromisoformat(raw_end.replace('Z', '+00:00'))
        if end.tzinfo is None or end <= now or end > now + timedelta(days=32):
            raise ValueError('invalid account cycle')
        if account.get('error') or not now.timestamp() - 12 * 3600 < checked <= now.timestamp():
            return {'state': 'unverified', 'reason': 'account snapshot stale or unavailable'}
        money = lambda value: int(Decimal(str(value)) * 1_000_000)
        pair = Config.APIFY_DISCOVERY_CAP_USD + Config.APIFY_DETAILS_CAP_USD
        days_left = calendar.monthrange(now.year, now.month)[1] - now.day + 1
        local_protected = money(days_left * Config.RUNS_PER_DAY * pair)
        account_protected = money(math.ceil((end - now).total_seconds() / 86400)
                                  * Config.RUNS_PER_DAY * pair)
        period = now.strftime('%Y-%m')
        local_used = spent_micro(conn, period)
        if 'phase' in {row[1] for row in conn.execute('PRAGMA table_info(apify_jobs)')}:
            local_used -= spent_micro(conn, period, 'north_america')
        unmetered = unmetered_micro(conn, checked)
        local_room = money(Config.APIFY_MONTHLY_LIMIT_USD) - local_used - local_protected
        account_room = money(included - spent) - account_protected - unmetered
        return {'state': 'protected' if min(local_room, account_room) <= 0 else 'headroom',
                'account_checked': checked,
                'calendar_schedule_cap_usd': local_protected / 1_000_000,
                'account_schedule_cap_usd': account_protected / 1_000_000,
                'conservative_unmetered_usd': unmetered / 1_000_000,
                'calendar_headroom_usd': local_room / 1_000_000,
                'account_headroom_usd': account_room / 1_000_000,
                'additional_headroom_usd': max(0, min(local_room, account_room)) / 1_000_000}
    except (KeyError, TypeError, ValueError, OverflowError, ArithmeticError, sqlite3.Error):
        return {'state': 'unverified', 'reason': 'account or ledger inputs unavailable'}


def apify_paused_until(account: dict, now=None):
    """End of the billing cycle when the account's own ceiling already refuses runs.

    Needs a fresh authenticated reading: a stale or incomplete one never pauses
    the scheduled search, and a new billing cycle ends the pause by itself.
    """
    now = now or datetime.now(timezone.utc)
    try:
        end = datetime.fromisoformat(account['usage_cycle']['endAt'].replace('Z', '+00:00'))
        ceiling, usage, checked = (account[k] for k in ('account_usage_ceiling_usd', 'usage_usd', 'checked'))
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (ceiling, usage, checked)):
            return None
        fresh = not account.get('error') and now.timestamp() - 12 * 3600 < checked <= now.timestamp()
        return end if fresh and now < end <= now + timedelta(days=32) and usage >= ceiling else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def apify_forecast(account: dict, now=None) -> dict:
    """Upper-bound scheduled costs, not a prediction of actual charges/balance."""
    now = now or datetime.now(timezone.utc)
    try:
        raw_end = account['usage_cycle']['endAt']
        if not isinstance(raw_end, str):
            return {}
        end = datetime.fromisoformat(raw_end.replace('Z', '+00:00'))
        included, spent = float(account['included_monthly_usd']), float(account['usage_usd'])
        if not math.isfinite(included) or not math.isfinite(spent) or included < 0 or spent < 0:
            return {}
        if end.tzinfo is None or end <= now or end > now + timedelta(days=32):
            return {}
        local = now.astimezone(ZoneInfo(Config.SEARCH_TIMEZONE))
        hours = {int(h) for h in Config.SEARCH_HOURS.split(',') if h.strip().isdigit() and 0 <= int(h) <= 23}
        cycles = 0
        for day in range(34):
            date = local + timedelta(days=day)
            for hour in hours:
                slot = date.replace(hour=hour,minute=0,second=0,microsecond=0)
                cycles += int(now < slot < end)
        cap = cycles * (Config.APIFY_DISCOVERY_CAP_USD + Config.APIFY_DETAILS_CAP_USD)
        remaining = max(0, included-spent)
        return {'scheduled_cycles':cycles, 'scheduled_cap_usd':round(cap,4),
                'included_remaining_usd':round(remaining,4),
                'cap_above_included_usd':round(max(0,cap-remaining),4)}
    except (KeyError, TypeError, ValueError):
        return {}


def snapshot() -> dict:
    now = datetime.now(timezone.utc)
    apify_account = read('apify:account', {})
    data = {
        "brave": {"configured": bool(Config.BRAVE_API_KEY), "reserved": 0,
                  "limit": Config.BRAVE_MONTHLY_QUOTA, "unit": "cereri", "period": f"{now:%Y-%m} UTC"},
        "apify": {"configured": bool(Config.APIFY_TOKEN), "reserved": 0,
                  "limit": Config.APIFY_MONTHLY_LIMIT_USD, "unit": "USD", "period": f"{now:%Y-%m} UTC"},
        'serper': {'configured':bool(Config.SERPER_API_KEY), 'reserved':0,
                   'limit':Config.SERPER_TOTAL_CREDITS, 'unit':'cereri', 'period':'alocație totală, fără reînnoire automată'},
    }
    conn = connect()
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'provider_reservations' in tables:
            data['serper']['reserved'] = conn.execute("SELECT coalesce(sum(units),0) FROM provider_reservations WHERE provider='serper'").fetchone()[0]
        if "scraper_runs" in tables:
            row = conn.execute("SELECT last_run FROM scraper_runs WHERE scraper=?",
                               (f"brave_quota:{now:%Y-%m}",)).fetchone()
            data["brave"] = {"configured": bool(Config.BRAVE_API_KEY), "reserved": int(row[0]) if row else 0,
                             "limit": Config.BRAVE_MONTHLY_QUOTA, "unit": "cereri", "period": f"{now:%Y-%m} UTC"}
        if "apify_jobs" in tables:
            if 'apify_costs' in tables:
                from apify_costs import ensure_table, spent_micro
                ensure_table(conn)
                amount = spent_micro(conn, f'{now:%Y-%m}')
            else:
                amount = conn.execute("SELECT coalesce(sum(cap),0) FROM apify_jobs WHERE period=?",
                                      (f"{now:%Y-%m}",)).fetchone()[0]
            data["apify"] = {"configured": bool(Config.APIFY_TOKEN), "reserved": amount / 1000000,
                             "limit": Config.APIFY_MONTHLY_LIMIT_USD, "unit": "USD",
                             "period": f"{now:%Y-%m} UTC"}
            if {'apify_costs', 'apify_cost_changes'} <= tables:
                data['apify_auxiliary_capacity'] = apify_auxiliary_capacity(conn, apify_account, now)
        if "scraper_stats" in tables:
            for provider, source in (("brave", "Brave Search"), ("apify", "Facebook Marketplace"), ('serper','France / Canada Search')):
                row = conn.execute("""SELECT error,run_at FROM scraper_stats
                    WHERE scraper=? AND raw_count>=0 ORDER BY id DESC LIMIT 1""", (source,)).fetchone()
                if row:
                    data[provider]["health"] = {"error": row[0] or "", "checked_at": row[1]}
        if "discovery_queue" in tables:
            checked = time.time()
            data['deferred_details'] = {}
            for name,total,due,never_claimed,oldest,due_never_claimed,oldest_due_never in conn.execute('''
                    SELECT namespace,count(*),sum(next_attempt<=?),sum(attempts=0),min(created),
                        sum(CASE WHEN attempts=0 AND next_attempt<=? THEN 1 ELSE 0 END),
                        min(CASE WHEN attempts=0 AND next_attempt<=? THEN created END)
                    FROM discovery_queue GROUP BY namespace''', (checked,checked,checked)):
                data['deferred_details'][name] = {
                    'saved':total, 'due':due, 'never_claimed':never_claimed,
                    'oldest_saved_hours':round(max(0,checked-oldest)/3600,1),
                    'due_never_claimed':due_never_claimed,
                    'oldest_due_never_claimed_hours':(
                        round(max(0,checked-oldest_due_never)/3600,1) if oldest_due_never is not None else None),
                }
    finally:
        conn.close()
    for name, key, limit, scale in (("tavily", Config.TAVILY_API_KEY, Config.TAVILY_ROLLING_CREDITS, 1),
                                  ("exa", Config.EXA_API_KEY, Config.EXA_ROLLING_BUDGET_USD, 1000000)):
        data[name] = {"configured": bool(key), "reserved": used(name) / scale,
                      "limit": limit, "unit": "credite" if name == "tavily" else "USD",
                      "period": "ultimele 31 zile", "health": read(name + ":health", {})}
    data["apify_account"] = apify_account
    data['apify_forecast'] = apify_forecast(data['apify_account'],now)
    data['tavily_account'] = read('tavily:account', {})
    data['backup'] = read('operations:backup', {})
    data['detail_worker'] = read('detail_worker:health', {})
    data["pushover"] = {"configured": bool(Config.PUSHOVER_APP_TOKEN and Config.PUSHOVER_USER_KEY),
                        "health": read("pushover:health", {}), "quota": read("pushover:quota", {})}
    return data


async def refresh_accounts() -> None:
    if not claim_window("metering:last_check", 6 * 3600):
        return
    async with httpx.AsyncClient(timeout=15) as client:
        if Config.APIFY_TOKEN:
            cached = read("apify:account", {})
            try:
                headers = {"Authorization": "Bearer " + Config.APIFY_TOKEN}
                sampled_before = time.time()  # jobs racing the usage GET remain outside this snapshot
                usage = await client.get("https://api.apify.com/v2/users/me/usage/monthly", headers=headers)
                usage.raise_for_status()
                profile = await client.get("https://api.apify.com/v2/users/me", headers=headers)
                profile.raise_for_status()
                limits = await client.get("https://api.apify.com/v2/users/me/limits", headers=headers)
                limits.raise_for_status()
                u, p, lim = usage.json()["data"], profile.json()["data"].get("plan", {}), limits.json()["data"]
                account_used = float(u["totalUsageCreditsUsdAfterVolumeDiscount"])
                value = {"usage_usd": account_used, "usage_cycle": u.get("usageCycle", {}),
                    "included_monthly_usd": p.get("monthlyUsageCreditsUsd"),
                    "plan_base_usd": p.get("monthlyBasePriceUsd"),
                    "account_usage_ceiling_usd": (lim.get("limits") or {}).get("maxMonthlyUsageUsd"),
                    "checked": sampled_before, "error": ""}
                write("apify:account", value)
                from apify_auth import mark_valid
                mark_valid()
                from apify_costs import reconcile
                # Reuse the authenticated metadata client; GETs spend no Actor
                # credits and do not replace a single discovery/detail request.
                await reconcile(client)
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                status = exc.response.status_code if isinstance(exc,httpx.HTTPStatusError) else None
                from apify_auth import mark_rejected
                mark_rejected(status)
                detail = ('HTTP 401: APIFY_TOKEN invalid; replace in Railway' if status==401 else
                          f'HTTP {status}' if status else type(exc).__name__)
                cached.update({"error": detail, "failed_at": time.time()})
                write("apify:account", cached)
                log.warning("Apify metering unavailable (%s)", detail)
        if Config.TAVILY_API_KEY:
            cached = read('tavily:account', {})
            try:
                from provider_metering import tavily_usage
                sampled_before = time.time()
                response = await client.get('https://api.tavily.com/usage',
                    headers={'Authorization':'Bearer '+Config.TAVILY_API_KEY})
                response.raise_for_status()
                write('tavily:account', tavily_usage(response.json(),sampled_before))
            except (httpx.HTTPError,ValueError,KeyError,TypeError) as exc:
                cached.update(error=type(exc).__name__,failed_at=time.time())
                write('tavily:account',cached)
                log.warning('Tavily usage metering unavailable (%s); search remains independent',type(exc).__name__)
        if Config.PUSHOVER_APP_TOKEN:
            from pushover_notifier import PushoverNotifier
            push = PushoverNotifier()
            await push.validate()
            result = await push.request("GET", "apps/limits.json")
            if result:
                write("pushover:quota", {k: result[k] for k in ("limit", "remaining", "reset") if k in result}
                      | {"checked": time.time()})


def warning_events(data: dict) -> list:
    result = []
    backup = data.get('backup', {})
    if backup.get('error'):
        result.append(('backup:failed', 'Copia SQLite sau testul de restaurare a eșuat; verificare necesară.'))
    for name in ("brave", "apify", "tavily", "exa", "serper"):
        row = data.get(name, {})
        if not row.get("configured"):
            continue
        amount, limit = row.get("reserved", 0), row.get("limit", 0)
        if limit <= 0 or amount >= limit * 0.8:
            level = "exhausted" if limit <= 0 or amount >= limit else "95" if amount >= limit * .95 else "80"
            if name == 'serper' and level == 'exhausted':
                # A lifetime allowance never renews, unlike every other provider here.
                result.append(('serper:lifetime:exhausted',
                    f"Căutarea prin Google (Serper) este OPRITĂ: cele {limit:.0f} credite unice sunt consumate și nu se "
                    "reînnoiesc. Celelalte surse continuă. Reia căutarea un pachet nou de credite și mărirea "
                    "SERPER_TOTAL_CREDITS cu numărul lor."))
                continue
            result.append((f"{name}:budget:{level}",
                f"{name.title()}: rezervări bot {amount:.2f}/{limit:.2f} {row.get('unit', '')}; verifică resursele."))
        if (row.get("health") or {}).get("error"):
            result.append((f"{name}:access:{row['health']['error']}",
                           f"{name.title()}: ultimul acces a eșuat ({row['health']['error']})."))
    account = data.get("apify_account", {})
    paused = apify_paused_until(account)
    if paused:
        local = (paused + timedelta(seconds=1)).astimezone(ZoneInfo(Config.SEARCH_TIMEZONE))
        result.append(('apify:facebook:paused:' + paused.date().isoformat(),
            f"Căutarea directă Facebook Marketplace este OPRITĂ până la {local:%d.%m.%Y}: contul Apify a atins plafonul de "
            f"${account['account_usage_ceiling_usd']:.2f} (consum ${account['usage_usd']:.2f}). Anunțurile Facebook mai pot apărea "
            "doar prin motoarele de căutare. Se reia singură la reînnoire sau după ce mărești plafonul în contul Apify."))
    elif not account.get("error") and account.get("checked", 0) > time.time() - 12 * 3600:
        forecast = data.get('apify_forecast') or apify_forecast(account)
        if forecast.get('cap_above_included_usd', 0) > 0:
            result.append(('apify:forecast:included',
                f"Apify: pentru {forecast['scheduled_cycles']} ture până la reînnoire, plafonul planificat este "
                f"${forecast['scheduled_cap_usd']:.2f}, față de ${forecast['included_remaining_usd']:.2f} credite incluse rămase. "
                "Consumul efectiv poate fi mai mic; verifică resursele înainte de epuizare. Nu s-au cumpărat credite."))
        included = account.get("included_monthly_usd")
        if isinstance(included, (int, float)) and included > 0 and account.get("usage_usd", 0) >= included * 0.8:
            level = "exhausted" if account['usage_usd'] >= included else "95" if account['usage_usd'] >= included * .95 else "80"
            result.append((f"apify:account:{level}", f"Apify cont: consum ${account['usage_usd']:.2f} din ${included:.2f} incluse în plan; alte taxe/credite pot exista."))
    push = data.get("pushover", {})
    tavily = data.get('tavily_account', {})
    if not tavily.get('error') and tavily.get('checked',0) > time.time()-12*3600:
        scopes = [('plan',tavily.get('account',{}),'plan_usage','plan_limit'),
                  ('cheie',tavily.get('key',{}),'usage','limit')]
        high = []
        for label,row,usage_key,limit_key in scopes:
            amount,limit = row.get(usage_key),row.get(limit_key)
            if isinstance(amount,(int,float)) and isinstance(limit,(int,float)) and (limit==0 or amount >= limit*.8):
                level = 3 if amount>=limit else 2 if amount>=limit*.95 else 1
                high.append((level,f'{label}: {amount:g}/{limit:g} credite'))
        if high:
            result.append(('tavily:account:'+str(max(x[0] for x in high)),
                'Tavily consum real — '+ '; '.join(x[1] for x in high) +
                '. Limita cheii și planul sunt separate; pay-as-you-go nu este activat de bot.'))
    if push.get("configured") and (push.get("health") or {}).get("error"):
        result.append(("pushover:access:" + str(push["health"]["error"]),
                       "Pushover: canalul suplimentar raportează o eroare; verifică /resurse."))
    return result


def warnings(data: dict) -> list:
    return [message for _, message in warning_events(data)]


def text() -> str:
    data = snapshot()
    lines = ["🔋 <b>Resurse de căutare și alerte</b>", "Rezervările botului includ cererile cu răspuns incert; nu reprezintă soldul contului."]
    for name in ("brave", "apify", "tavily", "exa", "serper"):
        row = data.get(name, {})
        if not row.get("configured"):
            lines.append(f"⚪ {name.title()}: neconfigurat")
            continue
        lines.append(f"• {name.title()}: {row['reserved']:.2f}/{row['limit']:.2f} {row['unit']} rezervate · {row['period']}")
        if (row.get("health") or {}).get("error"):
            lines.append("⚠️ " + html.escape(str(row["health"]["error"])))
    account = data.get("apify_account", {})
    if account.get("checked"):
        checked = datetime.fromtimestamp(account["checked"], timezone.utc).strftime("%d.%m %H:%M UTC")
        lines.append(f"Apify: consum real de cont ${account['usage_usd']:.2f} (verificat {checked}).")
        cycle = account.get("usage_cycle", {})
        lines.append(f"Ciclu cont: {str(cycle.get('startAt', ''))[:10]} – {str(cycle.get('endAt', ''))[:10]}.")
        lines.append("Plafonul contului și creditele incluse sunt diferite de soldul disponibil.")
    if account.get("error"):
        lines.append("⚠️ Actualizarea consumului Apify a eșuat; valorile păstrate pot fi vechi.")
    capacity = data.get('apify_auxiliary_capacity', {})
    if capacity.get('state') in ('headroom', 'protected'):
        lines.append(f"Apify probe suplimentare: ${capacity['additional_headroom_usd']:.2f} marjă conservatoare înaintea unei noi rezervări.")
        lines.append(f"Protecție ture: ${capacity['calendar_schedule_cap_usd']:.2f} în luna botului; "
                     f"${capacity['account_schedule_cap_usd']:.2f} în ciclul contului. Nu se adună.")
        lines.append(f"Costuri neconfirmate/ulterioare citirii contului: ${capacity['conservative_unmetered_usd']:.2f} "
                     "protejate conservator; nu sunt consum confirmat suplimentar.")
        lines.append("Aceste sume sunt plafoane de protecție, nu cheltuieli viitoare dovedite sau o alimentare necesară.")
    elif capacity:
        lines.append("Apify: marja pentru probe nu este verificată; lipsesc date actuale suficiente.")
    tavily = data.get('tavily_account', {})
    if tavily.get('checked'):
        plan,key = tavily.get('account',{}),tavily.get('key',{})
        key_limit = 'fără limită proprie' if key.get('limit') is None else str(key['limit'])
        checked = datetime.fromtimestamp(tavily['checked'],timezone.utc).strftime('%d.%m %H:%M UTC')
        lines.append(f"Tavily cont: {plan.get('plan_usage','?')}/{plan.get('plan_limit','?')} credite plan; "
                     f"cheie {key.get('usage','?')}/{key_limit} (verificat {checked}). Pay-as-you-go este separat.")
    if tavily.get('error') or tavily.get('checked',time.time()) < time.time()-12*3600:
        lines.append('⚠️ Datele contului Tavily pot fi vechi; rezervările locale nu sunt soldul contului.')
    push = data["pushover"]
    lines.append("🔔 Pushover: " + ("configurat" if push["configured"] else "neconfigurat; Telegram rămâne activ"))
    if push.get("quota"):
        lines.append(f"Pushover: {push['quota'].get('remaining', '?')} mesaje API rămase la ultima verificare.")
    backup = data.get('backup', {})
    if backup.get('checked'):
        lines.append('💾 Copie SQLite cu restaurare verificată: ' +
                     datetime.fromtimestamp(backup['checked'], timezone.utc).strftime('%d.%m %H:%M UTC'))
    cycles = Config.RUNS_PER_DAY * 31
    brave = cycles * Config.BRAVE_QUERIES_PER_RUN
    tavily = cycles * (Config.TAVILY_QUERIES_PER_RUN + Config.TAVILY_EXTRA_QUERIES_PER_RUN)
    exa = cycles * (Config.EXA_QUERIES_PER_RUN + Config.EXA_EXTRA_QUERIES_PER_RUN) * .017
    exa += 2 * 620 * .001  # Primary-page checks + identical Willhaben query fallback.
    exa += 186 * .001      # Six final Gumtree fallback pages/day.
    lines.append(f'Plan la 31 zile: Brave {brave} cereri; Tavily {tavily} credite; Exa ≤ ${exa:.2f}. '
                 'Apify: costurile confirmate înlocuiesc rezervările; cele incerte rămân integral rezervate.')
    lines += [html.escape(s) for s in warnings(data)]
    return "\n".join(lines)


async def tick(notifier) -> None:
    await refresh_accounts()
    issues = [(key, message) for key, message in warning_events(snapshot())
              if (read("resources:warned:" + key, 0) or 0) <= time.time() - 24 * 3600]
    if not issues:
        return
    # Deduplicate a persistent problem across hourly checks and deploys. A
    # failed Telegram send is not marked as delivered and is retried next time.
    if await notifier.send("⚠️ <b>Resurse / acces: verificare necesară</b>\n" +
                           "\n".join(html.escape(message) for _, message in issues) +
                           "\nCelelalte surse continuă. Detalii: /resurse"):
        for key, _ in issues:
            write("resources:warned:" + key, time.time())

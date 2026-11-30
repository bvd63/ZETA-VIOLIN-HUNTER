# Căutări second-hand și alerte native

Botul efectuează căutările complete la 10:00 și 22:00 în Europa/București. Căutarea rapidă Reverb rulează la minutul 15 conform protecțiilor existente. Mercatino Musicale verifică în plus căutarea italiană pentru Zeta la viori și viole folosite. Paginile suplimentare și ofertele individuale trec prin coada persistentă de verificare.

## Cum activezi alertele gratuite de la platforme

1. Folosește o căsuță dedicată sau un dosar separat pentru mesajele trimise de platforme. Activează IMAP prin TLS pe portul 993 și o parolă de aplicație dacă furnizorul o permite. Un cont care impune exclusiv OAuth necesită o integrare diferită.
2. Salvează căutările pe platforme și activează livrarea lor prin e-mail. Începe cu Willhaben și Kijiji. Salvează căutarea largă „Zeta” în categoria instrumentelor. Adaugă separat aliasurile care te interesează. Pe Kijiji poți folosi engleza și franceza, cu opțiunea de vânzare „Offering”. Frecvența mesajelor este stabilită de fiecare platformă. [Willhaben Suchagent](https://hilfe.willhaben.at/hc/de/articles/360021519039-Was-ist-der-Suchagent-und-wie-kann-ich-einen-erstellen) · [Kijiji Search Alerts](https://community.kijiji.ca/t/how-to-create-search-alerts/165)
3. În variabilele serviciului Railway salvează `NATIVE_MAIL_IMAP_HOST`, `NATIVE_MAIL_IMAP_USER` și `NATIVE_MAIL_IMAP_PASSWORD`. Opțional, `NATIVE_MAIL_IMAP_FOLDER` indică dosarul ales. Valoarea implicită este `INBOX`. Aplică schimbările în serviciu.
4. După primirea unui e-mail real, verifică în `/status` privat `native_mail.poll`, `native_mail.verification` și `delivery_pipeline.recent_native_mail_items`. „Mesaj procesat” înseamnă că botul l-a examinat. „Link în coadă” înseamnă că a extras un URL individual. Câmpul `telegram_accepted_at` atestă acceptarea alertei de către API. Confirmarea utilizatorului se înregistrează prin buton.

Cititorul examinează dosarul la fiecare trei minute. Acceptă linkuri individuale directe de pe Willhaben, Kijiji, Kleinanzeigen, Leboncoin, Reverb, Subito și Ricardo. Mesajele care conțin doar linkuri de urmărire către un intermediar apar la `no_item_links`. Poziția de citire se păstrează în SQLite și se procesează până la opt mesaje pe rundă. E-mailurile mari sau cu prea multe linkuri rămân în căsuță și sunt contabilizate pentru inspecție. Verificarea imediată a paginilor are patru locuri pe rundă și cedează locul turelor principale. Telegram și Pushover folosesc configurația existentă.

## Ce se poate măsura

Pentru același ID de pe aceeași platformă se păstrează primele observații ale celor două căi și starea la livrarea Telegram. Timpul măsurat pornește când botul observă oferta. Indicatorii includ observațiile înregistrate după activarea acestei versiuni. Absența unei perechi poate însemna că a doua cale încă nu a observat oferta. O identitate confirmată cu disponibilitate incertă urmează politica de reverificare și etichetare. O ofertă vândută sau rezervată este oprită.

Un colector poate returna și o pistă salvată anterior. Pentru o concluzie despre prospețimea căutării se verifică separat interogările efectiv executate în tura respectivă.

Pe Mercari Japonia, stările „vândut” și „în tranzacție” se păstrează pentru ID-ul exact al ofertei. O pistă mai veche pentru același ID poate reveni în coadă. Înainte de alertă și de reamintire, botul verifică ultima stare cunoscută. O dovadă ulterioară directă de disponibilitate pe același ID poate redeschide oferta. Raportul arată separat câte pagini conțin mai multe rânduri decât totalul declarat de Mercari pentru termenul căutat. Apartenența acelor rânduri la căutare rămâne incertă.

Pe Craigslist, după cele patru căutări programate pentru fiecare zonă, botul poate relua până la 32 de cereri care au primit răspunsul temporar „That url is unsupported”. Cererile restante se păstrează în SQLite. Raportul arată câte au fost reluate și câte au furnizat apoi un răspuns valid, separat pentru SUA și Canada.

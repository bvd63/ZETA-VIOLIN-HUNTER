"""Additional discovery vocabulary isolated from every existing search cursor."""
from contextvars import ContextVar

round_number = ContextVar('supplemental_violin_search', default=None)
WORDS = {
    'en': ('electric violin','MIDI fiddle','5 string violin','four string electric fiddle','electric fiddle','violin'),
    'fr': ('violon électrique','violon MIDI','violon 5 cordes','violon électrique 4 cordes','violon'),
    'de': ('elektrische Geige','E-Geige','MIDI Violine','fünfsaitige Geige','Geige'),
    'es': ('violín eléctrico','violín MIDI','violín de cinco cuerdas','violín'),
    'nl': ('elektrische viool','MIDI viool','vijfsnarige viool','viool'),
    'it': ('violino elettrico','violino MIDI','violino cinque corde','violino'),
    'pl': ('skrzypce elektryczne','skrzypce MIDI','skrzypce pięciostrunowe','skrzypce'),
    'pt': ('violino elétrico','violino MIDI','violino cinco cordas'),
    'ja': ('エレキバイオリン','電子バイオリン','5弦バイオリン','バイオリン'),
    'ko': ('전자바이올린','일렉 바이올린','5현 바이올린','바이올린'),
    'zh': ('电小提琴','五弦小提琴','電小提琴'), 'no':('elektrisk fiolin','femstrengers fiolin'),
    'sv':('elfiol','elektrisk fiol'), 'da':('elektrisk violin','femstrenget violin'),
    'fi':('sähköviulu','viisikielinen viulu'), 'uk':('електроскрипка','п’ятиструнна скрипка'),
    'bg':('електрическа цигулка','петструнна цигулка')
}

def term(language, turn):
    words = WORDS.get(language,WORDS['en'])
    return words[turn % len(words)]

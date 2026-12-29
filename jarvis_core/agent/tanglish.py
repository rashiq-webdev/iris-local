"""Meanings of common Tamil words written with English letters ("Tanglish"), for the words that are in a request.

A small local model reads Tanglish badly and turns "don't" around: a 9B read "Send pannidatha" (do not send it) as "Send it", and "only
march.txt stays" as "move only march.txt". Asking it for an English version first did not help: it made the same mistakes there. Given
the meaning of each word beside the request it gets most of them right. A fixed list and three spelling rules, no model and no network.
"""
import re

WORDS = {}


def _add(meaning, *spellings):
    for spelling in spellings:
        WORDS[spelling] = meaning


# questions
_add("what","enna","yenna")
_add("where","enga","engae","enge","engana")
_add("when","eppo","eppa","eppothu")
_add("who","yaaru","yaar","yaru","yar")
_add("how many","ethana","ethanai","eththana","yethana")
_add("how much","evlo","evalo","evvalavu","yevlo")
_add("why","yen","en","ethuku","edhuku")
_add("how","epdi","eppadi","yepdi")
_add("which","entha","endha","edhu","ethu")
# do
_add("tell","sollu","sollunga","solunga")
_add("look at","paathu","paaru","paarunga","paathutu")
_add("read","padi","padichu","padichitu","padinga","vaasi")
_add("open","thira","thirandhu","thoranthu")
_add("write","ezhudhu","ezhuthu","eludhu","ezhudhunga","ezhudhi")
_add("put","podu","podunga","pottu","potudu")
_add("change it","maathu","maathidu","maathunga","maatru","maathi")
_add("remove it","thooku","thookidu","thookiru","eduthudu","eduthuru","azhi","azhichidu")
_add("leave it as it is","vittudu","vitudu","vitturu","vidu")
_add("send","anuppu","anupu","anuppunga","anupidu")
_add("keep","vechiko","vechuko","vechidu","vachiko","vai")
_add("do","pannu","pannunga","pannidu","panniko","pannudu","sei")
_add("doing / to do","panna")
_add("did, and then","panni","pannitu","pannittu")
_add("correct it","sariya","seri pannu")
_add("add up","kootu","kooti","kootti")
_add("divide","piri","pirichu")
_add("find","kandupidi","thedu","thedi")
_add("give","kudu","kudunga","thaa")
_add("take","edu","eduthu","edunga")
_add("have to leave (go)","kelambanum","kilambanum")
_add("leave (go)","kelambu")
_add("have to wake up","ezhunthukanum","ezhundhukanum","elundhukanum","ezhundhirikanum")
_add("to bathe","kulikka","kulika")
_add("to eat","saapida","sapda","saapda")
_add("to come","vara")
_add("to go","poga","pogum")
_add("must go","poganum")
_add("want, need","venum","vennum")
_add("it takes / will be","aagum")
_add("came to, became","aachu","aayiduchu")
_add("let it stay","irukatum","irukkatum")
_add("is, are there","irukku","iruku","irukka")
_add("that are there","irukura","irukkura","irukira")
_add("if there is","irundha","iruntha")
_add("from","irundhu","irunthu","lerundhu")
_add("is happening","nadakkuthu","nadakuthu","nadakudhu")
# not
_add("not, is not there","illa","illai","ila")
_add("NOT wanted, don't","vendam","venam","venaam")
_add("can NOT","mudiyadhu","mudiyathu","mudiyaadhu")
_add("could NOT","mudiyala")
_add("without","illama","illaama")
_add("except","thavira","thavara")
# small words
_add("only","mattum","matum","mattu")
_add("but","aana","aanaa","aanal")
_add("other","vera","vere")
_add("nothing / anything","edhuvum","ethuvum","edhum")
_add("anything, if any","edhavadhu","ethavathu","edhachum")
_add("still, yet","innum","inum")
_add("spending, cost", "selavu", "selavaa", "selavuku")
_add("it comes to, it costs", "aagudhu", "aaguthu", "aagudu")
_add("was there, had", "irundhuchu", "irunthuchu", "irundhichu", "irundhudhu")
_add("came", "vandhuchu", "vanthuchu", "vandhichu", "vandhudhu")
_add("spent / did", "panniten", "pannitten", "pannen", "pannunen")
_add("gave, paid", "kuduthen", "kudutthen", "kuduthuten", "koduthen")
_add("got", "kedachudhu", "kedachuchu", "kidaichudhu")
_add("to give, to pay", "kudukkanum", "kudukanum", "kodukkanum")
_add("each person's share", "aalukku", "aaluku", "thalaikku", "thalaiku")
_add("persons", "aalu", "aalunga", "aatkal")
_add("rupees", "rubaa", "ruba", "rooba", "rubai", "roobai")
_add("in the hand, with me", "kaiyila", "kaila", "kitta", "enkitta")
_add("in the shop", "kadaila", "kadaiyila")
_add("we", "naanga", "naama", "namma")
_add("I go", "poren", "poven", "poguren")
_add("salary", "sambalam", "samalam")
_add("price", "vilai")
_add("debt, loan", "kadan")
_add("half", "paadhi", "paathi")
_add("every day", "dhinamum", "dinamum", "thinamum")
_add("rice", "arisi")
_add("milk", "paal")
_add("all","ella","ellam","ellaam","ellathayum","ellathaiyum","ellathukum","ellaarum")
_add("the rest","meethi","meedhi")
_add("left over, remaining","micham","micha","meedham","meetham")
_add("old","pazhaya","palaya","pazhiya")
_add("new","pudhu","puthu","pudhusa")
_add("mistake, wrong","thappu","thappa")
_add("correct","sari","seri","correcta")
_add("same as it is","appadiye","apdiye","appidiye")
_add("then, after that","apram","apuram","appuram","aprom")
_add("before, ago","munnadi","munadi","mundhi")
_add("after","pinnadi","apparam")
_add("altogether, total","mothama","motham","mottham")
_add("times","thadava","thadavai")
_add("a little / please","konjam")
_add("a lot","romba","rombha")
_add("more than","mela")
_add("less","kammi")
_add("more, most","adhigam","athigam","jaasthi")
_add("only one","onna","onnu")
_add("two","rendu","randu")
_add("three","moonu")
_add("one, a","oru")
_add("that","andha","antha","adha","atha","adhu","athu")
_add("in it","adhula","athula")
_add("this","indha","intha","idha","idhu")
_add("they","avanga")
_add("them","avangala")
_add("he","avan","avar")
_add("she","ava")
_add("I","naan")
_add("to me","enakku","enaku")
_add("you","nee","neenga")
_add("name","per","peru","peyar")
_add("place","idam","edam")
_add("money","kaasu","panam")
_add("minutes","nimisham","nimisam")
_add("hours, o'clock","mani","manikku")
_add("day","naal")
_add("tomorrow","naalaiku","naalaikku","nalaiku","naalai")
_add("today","innaiku","innaikku","inniku")
_add("yesterday","nethu","netru")
_add("week","vaaram")
_add("month","maasam")
_add("house","veedu","veetu","veettu")
_add("rent","vaadagai","vadagai")
_add("shop","kadai","kadaiku")
_add("electricity bill","current")
_add("that / called","nu","nnu")
_add("in","la","ila")
_add("work, task", "velai", "vela")
_add("finished", "mudinja", "mudinjadhu", "mudicha", "mudichutu")
_add("NOT finished", "mudiyadhadhu", "mudiyaadha", "mudikala")
_add("song", "paatu", "paattu")
_add("last (before this one)", "pona")
_add("next", "adutha", "aduthu")
_add("in minutes", "nimishathuku", "nimishathula", "nimishathukku")
_add("in the month", "maasathula", "maasathuku")
_add("from home", "veetla", "veetula")
_add("if not, otherwise", "illana", "illaati", "illenna")
_add("to anyone", "yaarukum", "yarukum")
_add("the one that is", "irukuradha", "irukradha", "irukuradhu")
_add("what is asked: is it", "irukka")
_add("below", "keela", "kela", "keezha")
_add("above", "mele")
_add("inside", "ulla", "ulle")
_add("first", "mudhal", "mudhalla", "modhal")
_add("last", "kadaisi")
_add("big", "periya", "perusu")
_add("small", "chinna", "sinna")
_add("good", "nalla")
_add("quickly", "seekiram", "seekram")
_add("later", "piragu")
_add("now", "ippo", "ippa")
_add("night", "raathiri", "nightu")
_add("morning", "kaalaila", "kaalai")
_add("evening", "saayangalam", "sayangalam")
_add("already", "yerkanave", "erkanave")
_add("again", "marubadiyum", "thirumba")
_add("every, each", "ovvoru", "ovoru")
_add("to buy", "vaanga")
_add("bought", "vaanginen", "vaanguna", "vaangina")
_add("list, count", "kanakku")
_add("ask", "kelu", "kelunga")
_add("wait", "iru", "wait pannu")
_add("stop", "niruthu", "niruthunga")
_add("start", "aarambi", "thodangu")
_add("compare", "oppidu")
_add("which one is more", "edhu adhigam")
_add("don't forget", "marakkadha", "marakatha")
SKIP = {"nu","nnu","la","ila","oru","en","ah","vai","sari","seri","ava","per","edu","vara","mani","current"}      # noise, or also an English word
STEMS = {"pann":"do","maath":"change","anupp":"send","anup":"send","thod":"touch","azhi":"remove","eduth":"take","edukk":"take","ezhudh":"write","ezhuth":"write","poda":"put","pod":"put","sollad":"tell","soll":"tell","thookk":"remove","thook":"remove","thirak":"open","kudu":"give","kuduk":"give","var":"come","pog":"go","po":"go","padik":"read","sey":"do","vai":"keep","vaik":"keep","maar":"change","mara":"forget","kett":"ask","kekk":"ask","kalak":"mix","nirut":"stop"}
_DONT = re.compile(r"^([a-z]+?)(?:i[dt]+)?(?:aa?)(?:th|dh|d|t)(?:a|e|ae|inga|eenga|enga)$")
_NOTDONE = re.compile(r"^([a-z]+?)(?:k|kk)?ala$")


def _stem(s):
    for n in range(len(s), 1, -1):
        if s[:n] in STEMS and len(s) - n <= 3:
            return STEMS[s[:n]]
    return ""


def meaning(word):
    if word in SKIP:
        return ""
    if word in WORDS:
        return WORDS[word]
    m = _DONT.match(word)
    if m and _stem(m.group(1)):
        return f"do NOT {_stem(m.group(1))}"
    m = _NOTDONE.match(word)
    if m and _stem(m.group(1)):
        return f"did NOT {_stem(m.group(1))}"
    return ""

_PAIR = re.compile(r"\b([a-z]{3,})\s+(pann[a-z]*)(?:\s+(vendam|venam|venaam|koodadhu|kudadhu|koodathu))?\b")


def _pairs(text):
    """An English word with the Tamil helper "pannu" is one doing word: "send pannidatha" = do NOT send, "call panna vendam" = do NOT call."""
    out = {}
    for verb, helper, no in _PAIR.findall(text):
        if meaning(verb) or verb in SKIP:
            continue
        if no or meaning(helper).startswith("do NOT"):
            out[f"{verb} {helper}" + (f" {no}" if no else "")] = f"do NOT {verb}"
    return out


_PEOPLE = re.compile(r"\b(\d{1,4}) per\b(?=\s*(?:[.,;!?\n]|$|poren|poro|irukk|vandh|varu|sapp|saap|ku\b))")


def gloss(text):
    """'word = meaning; ...' for the words of `text`, or "" when fewer than two are known (then it is not Tanglish)."""
    text = (text or "").lower()
    seen = _pairs(text)
    covered = {part for pair in seen for part in pair.split()[1:]}
    for w in re.findall(r"(?<![\w./\\-])[a-z]+(?![\w/\\-]|\.\w)", text):
        if w not in seen and w not in covered and (m := meaning(w)):
            seen[w] = m
    if len(seen) < 2:
        return ""
    if (people := _PEOPLE.search(text)):       # "naanga 5 per" are five people, not five of something "per" something
        seen[people.group(0)] = f"{people.group(1)} people"
    return "; ".join(f"{k} = {v}" for k, v in seen.items())

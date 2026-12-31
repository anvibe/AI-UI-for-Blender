"""Which language a message is written in, from its small everyday words. The AI is then told by name, because left to guess it sometimes answers in another one."""
import re

WORDS = {
    "English": "the and is are it this that you can could we i to of in on with for make add put please more less how what why do does not my from here there now just but have want would should all one bit let",
    "Italian": "il lo la gli le un una di che e è non con per sono mi ti si puoi metti aggiungi fai questo questa del della nel nella al alla più come cosa perché ma ho vorrei tutto anche adesso qui rendi sposta",
    "Spanish": "el la los las un una de que y es no con por para son me te se puedes pon añade haz este esta del en al más como qué porqué pero quiero todo también ahora aquí mueve",
    "French": "le la les un une des de du que et est ne pas avec pour sont je tu il vous peux mets ajoute fais ce cette dans au aux plus comme quoi pourquoi mais veux tout aussi maintenant ici",
    "German": "der die das ein eine einen und ist nicht mit für sind ich du es sie kannst mach füge diese dieser dieses im in auf den dem mehr wie was warum aber will alles auch jetzt hier bitte",
    "Portuguese": "o os as um uma de que e é não com por para são me te se pode põe adiciona faz este esta do da no na ao mais como quê mas quero tudo também agora aqui você",
    "Dutch": "de het een en is niet met voor zijn ik je jij kun maak voeg deze dit dat in op meer hoe wat waarom maar wil alles ook nu hier graag"}
WORDS = {k: set(v.split()) for k, v in WORDS.items()}
SCRIPTS = (("Japanese", r"[\u3040-\u30ff]"), ("Korean", r"[\uac00-\ud7af]"), ("Chinese", r"[\u4e00-\u9fff]"), ("Russian or Ukrainian, whichever the message uses", r"[\u0400-\u04ff]"), ("Greek", r"[\u0370-\u03ff]"),
           ("Arabic", r"[\u0600-\u06ff]"), ("Hebrew", r"[\u0590-\u05ff]"), ("Hindi", r"[\u0900-\u097f]"), ("Thai", r"[\u0e00-\u0e7f]"))


def find(text):
    """The name of the language, or None if the message is too short or unclear to tell."""
    for name, letters in SCRIPTS:
        if len(re.findall(letters, text)) * 3 > len(re.findall(r"\w", text)):
            return name
    words = re.findall(r"[^\W\d_]+", text.lower())
    score = sorted(((sum(w in known for w in words), name) for name, known in WORDS.items()), reverse=True)
    if score[0][0] and score[0][0] > score[1][0]:
        return score[0][1]
    return None


def of_conversation(texts):
    """From the newest message; an unclear one, such as "ok", keeps the language used before it."""
    return next((n for n in map(find, reversed(texts)) if n), None)


def order(texts):
    name = of_conversation(texts)
    if name:
        return "[Write every answer in %s, the last one too.]" % name
    return "[Write every answer in the language of the message below, the last one too. Use English if you cannot tell.]"

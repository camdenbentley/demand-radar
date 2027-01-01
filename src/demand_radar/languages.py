from __future__ import annotations

from .detect import Pattern

# Optional language packs. English remains the default for compatibility.
# Each entry: id, category, regular expression, extraction mode.
_RAW = {
    "es": [
        ("would-pay", "willingness-to-pay", r"\b(?:pagaría|pagaríamos)\b", "after"),
        ("willing-to-pay", "willingness-to-pay", r"\b(?:estoy|estamos|estaría|estaríamos)\s+(?:dispuesto|dispuesta|dispuestos|dispuestas)\s+a\s+pagar\b", "after"),
        ("wish", "request", r"\b(?:ojalá|ojala)\s+(?:existiera|existiese|hubiera|hubiese|haya|exista)\b", "after"),
        ("searching", "request", r"\b(?:estoy|estamos)\s+buscando\s+(?=(?:una?|algún|alguna|el|la)?\s*(?:herramienta|aplicación|aplicacion|app|programa|software|servicio|plataforma|alternativa))\b", "after"),
        ("need", "request", r"\b(?:necesito|necesitamos|busco|buscamos|buscando)\s+(?=(?:una?\s+)?(?:buena\s+|buen\s+|mejor\s+)?(?:herramienta|aplicación|aplicacion|app|programa|software|servicio|plataforma|alternativa)\b)", "after"),
        ("anyone-know", "request", r"\b(?:alguien\s+conoce|hay\s+alguna?|hay\s+alguno|existe\s+alguna?|existe\s+un|existe\s+alguna|recomiendan\s+alguna?)\s+(?=(?:una?\s+)?(?:buena\s+|herramienta|aplicación|aplicacion|app|programa|software|servicio|plataforma|alternativa)\b)", "after"),
        ("cant-find", "request", r"\b(?:no\s+(?:encuentro|encontramos|puedo\s+encontrar)|debería\s+existir)\s+(?=(?:una?\s+)?(?:herramienta|aplicación|app|programa|software|servicio|alternativa)\b)", "after"),
        ("someone-build", "request", r"\balguien\s+(?:debería|deberia|podría)\s+(?:crear|hacer|desarrollar|construir)\b", "after"),
        ("manual", "workaround", r"\b(?:tengo|tenemos)\s+que\b[^.!?]{0,80}?\b(?:manualmente|a\s+mano)\b", "whole"),
        ("complaint", "complaint", r"\b(?:es\s+(?:muy|demasiado|súper)\s+(?:tedioso|tediosa|molesto|frustrante|lento)|(?:estoy|estamos)\s+(?:cansado|cansada|cansados|harto|harta|hartos)\s+de)\b", "whole"),
    ],
    "fr": [
        ("would-pay", "willingness-to-pay", r"\b(?:je\s+paierais|nous\s+paierions|je\s+suis\s+prêt(?:e)?\s+à\s+payer|nous\s+sommes\s+prêts\s+à\s+payer)\b", "after"),
        ("wish", "request", r"\b(?:j'aimerais\s+qu'il\s+(?:y\s+ait|existe)|si\s+seulement\s+il\s+existait|il\s+devrait\s+(?:y\s+avoir|exister))\b", "after"),
        ("searching", "request", r"\b(?:je\s+cherche|nous\s+cherchons|j'ai\s+besoin\s+d'|nous\s+avons\s+besoin\s+d'|je\s+ne\s+trouve\s+pas)\s*(?=(?:un|une|aucun|aucune)?\s*(?:bon|bonne|simple|meilleur|meilleure)?\s*(?:outil|application|appli|app|logiciel|service|plateforme|alternative)\b)", "after"),
        ("anyone-know", "request", r"\b(?:est[- ]ce\s+qu'il\s+existe|existe[- ]t[- ]il|y\s+a[- ]t[- ]il|quelqu'un\s+connaît|quelqu'un\s+connait|quelqu'un\s+connaîtrait)\s+(?=(?:un|une)?\s*(?:bon|bonne|simple)?\s*(?:outil|application|appli|app|logiciel|service|plateforme|alternative)\b)", "after"),
        ("someone-build", "request", r"\bquelqu'un\s+(?:devrait|pourrait)\s+(?:créer|faire|développer|construire)\b", "after"),
        ("manual", "workaround", r"\b(?:je\s+dois|nous\s+devons|il\s+faut)\b[^.!?]{0,80}?(?:\bmanuellement|\bà\s+la\s+main)\b", "whole"),
        ("complaint", "complaint", r"\b(?:c'est\s+(?:très|trop|vraiment)\s+(?:fastidieux|pénible|frustrant|ennuyeux)|j'en\s+ai\s+marre\s+d(?:e|')|nous\s+en\s+avons\s+marre\s+d(?:e|'))", "whole"),
    ],
    "de": [
        ("would-pay", "willingness-to-pay", r"\b(?:ich\s+würde|wir\s+würden)\s+(?:gerne?\s+|sofort\s+)?(?:dafür\s+)?(?:bezahlen|zahlen)\b", "after"),
        ("would-pay-for", "willingness-to-pay", r"\b(?:ich\s+würde|wir\s+würden)\s+(?:gerne?\s+|sofort\s+)?für\b(?=[^.!?]{1,120}\b(?:bezahlen|zahlen)\b)", "after"),
        ("willing-to-pay", "willingness-to-pay", r"\b(?:bereit|willig)\s*,?\s*(?:dafür\s+)?zu\s+(?:bezahlen|zahlen)\b", "after"),
        ("wish", "request", r"\b(?:ich\s+wünschte|ich\s+wünsche\s+mir|es\s+sollte\s+geben|wenn\s+es\s+doch)\b", "after"),
        ("wish-existed", "request", r"\b(?:es\s+wäre\s+schön\s+wenn|schön\s+wäre\s+es\s+wenn|schön\s+wäre,\s+wenn)\b", "after"),
        ("searching", "request", r"\b(?:ich\s+suche|wir\s+suchen|ich\s+brauche|wir\s+brauchen|gibt\s+es|kennt\s+jemand|kennt\s+ihr|wer\s+kennt)\s+(?=(?:(?:ein|eine|einen|irgendein|irgendeine|irgendeinen|gute|gutes|guten|einfache|einfaches)\s+){0,4}(?:tool|werkzeug|app|anwendung|software|programm|dienst|plattform|alternative|lösung)\b)", "after"),
        ("someone-build", "request", r"\b(?:jemand\s+sollte|man\s+sollte\s+endlich)\b(?=[^.!?]{0,100}\b(?:bauen|entwickeln|erstellen|programmieren)\b)", "after"),
        ("manual", "workaround", r"\b(?:ich\s+muss|wir\s+müssen)\b[^.!?]{0,80}?\b(?:manuell|von\s+hand)\b", "whole"),
        ("complaint", "complaint", r"\b(?:ist\s+(?:sehr|zu|total|extrem|richtig)\s+(?:mühsam|umständlich|zeitaufwendig|nervig|frustrierend)|ich\s+bin\s+es\s+leid)\b", "whole"),
    ],
    "pt": [
        ("would-pay", "willingness-to-pay", r"\b(?:eu\s+)?pagaria\b|\bpagaríamos\b|\b(?:estou|estamos)\s+(?:disposto|disposta|dispostos)\s+a\s+pagar\b", "after"),
        ("wish", "request", r"\b(?:queria\s+que\s+(?:existisse|houvesse)|gostaria\s+que\s+(?:existisse|houvesse)|quem\s+me\s+dera\s+que\s+existisse|deveria\s+existir)\b", "after"),
        ("searching", "request", r"\b(?:procuro|procuramos|estou\s+(?:procurando|à\s+procura\s+de)|preciso\s+de|precisamos\s+de|existe|há|alguém\s+conhece|alguem\s+conhece|não\s+encontro)\s+(?=(?:uma?\s+)?(?:boa\s+|bom\s+|melhor\s+)?(?:ferramenta|aplicativo|aplicação|app|programa|software|serviço|plataforma|alternativa)\b)", "after"),
        ("someone-build", "request", r"\balguém\s+(?:deveria|poderia)\s+(?:criar|fazer|desenvolver)\b", "after"),
        ("manual", "workaround", r"\b(?:tenho|temos|preciso)\s+(?:que\s+|de\s+)?[^.!?]{0,80}?\b(?:manualmente|à\s+mão)\b", "whole"),
        ("complaint", "complaint", r"\b(?:é\s+(?:muito|demasiado|super)\s+(?:tedioso|trabalhoso|frustrante|cansativo)|(?:estou|estamos)\s+(?:cansado|cansada|cansados|farto|farta)\s+de)\b", "whole"),
    ],
}

LANGUAGES = ("en", "es", "fr", "de", "pt")
LANGUAGE_PATTERNS = {
    lang: tuple(Pattern(lang + "-" + pid, category, regex, extract) for pid, category, regex, extract in entries)
    for lang, entries in _RAW.items()
}

# Keep online searches bounded; users can override these with --phrase.
SEARCH_PHRASES = {
    "es": ["estoy buscando una herramienta", "ojalá existiera", "pagaría por"],
    "fr": ["je cherche un outil", "existe-t-il un outil", "je paierais pour"],
    "de": ["ich suche eine App", "gibt es ein Tool", "ich würde dafür bezahlen"],
    "pt": ["procuro uma ferramenta", "existe uma ferramenta", "eu pagaria por"],
}

NEGATIONS = (
    r"(?:no|nunca|jamás|ne|pas|jamais|nicht|nie|niemals|kein|keine|não|nao)"
)
ADVERTISEMENTS = (
    r"\b(?:usa\s+(?:mi|nuestro)\s+código|código\s+de\s+descuento|enlace\s+de\s+afiliado|"
    r"he\s+creado\s+una\s+(?:app|aplicación|herramienta)|acabo\s+de\s+crear\s+una\s+(?:app|aplicación|herramienta)|"
    r"code\s+promo|lien\s+affilié|j'ai\s+(?:créé|lancé)\s+un(?:e)?\s+(?:outil|application|logiciel)|"
    r"rabattcode|werbelink|ich\s+habe\s+(?:eine|ein)\s+(?:neue\s+)?(?:app|tool)\s+(?:gebaut|entwickelt)|"
    r"cupom\s+de\s+desconto|link\s+de\s+afiliado|criei\s+uma\s+(?:ferramenta|aplicação))\b"
)
RESOLVED_PHRASES = (
    r"(?:\[(?:resuelto|solucionado|résolu|gelöst|resolvido)\]|"
    r"(?:edición|actualización|edit|mise\s+à\s+jour|atualização|nachtrag)\s*:\s*"
    r"(?:resuelto|solucionado|résolu|gelöst|resolvido))"
)

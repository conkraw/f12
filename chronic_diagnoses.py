"""Exact user-confirmed chronic-diagnosis phrases and read-only text matching.

Only saved diagnosis fields supply evidence. Names and safe aliases identify a
documented condition, never criteria inferred from medication, laboratory,
device, or related-syndrome data. Uncertain wording remains unselected review
evidence. Patient history can document a persistent condition, while a relative's
history, carrier status, screening, and planned procedures cannot establish it.

Alias references, reviewed 2026-12-10:
22q11.2/DiGeorge/velocardiofacial: https://www.ncbi.nlm.nih.gov/books/NBK1523/
CHARGE association: https://medlineplus.gov/genetics/condition/charge-syndrome/
Williams-Beuren: https://medlineplus.gov/genetics/condition/williams-syndrome/
CdLS: https://medlineplus.gov/genetics/condition/cornelia-de-lange-syndrome/
Monosomy 1p36: https://medlineplus.gov/genetics/condition/1p36-deletion-syndrome/
TSC: https://medlineplus.gov/genetics/condition/tuberous-sclerosis-complex/
Brittle bone disease: https://medlineplus.gov/genetics/condition/osteogenesis-imperfecta/
Named SMA types: https://medlineplus.gov/genetics/condition/spinal-muscular-atrophy/
Meningomyelocele: https://medlineplus.gov/ency/article/001558.htm
Kartagener: https://medlineplus.gov/genetics/condition/primary-ciliary-dyskinesia/
Aganglionic megacolon: https://www.ncbi.nlm.nih.gov/mesh/D006627
Pituitary insufficiency: https://medlineplus.gov/ency/article/000343.htm
21-hydroxylase deficiency: https://www.ncbi.nlm.nih.gov/books/NBK1171/
Inborn errors of immunity: https://www.ncbi.nlm.nih.gov/medgen/585013
Christmas disease: https://www.ncbi.nlm.nih.gov/books/NBK1495/
BMT/HSCT: https://www.cancer.gov/about-cancer/treatment/types/stem-cell-transplant
Sickle trait distinction: https://www.nhlbi.nih.gov/health/sickle-cell-disease/sickle-cell-trait
Mitochondrial myopathy: https://www.ninds.nih.gov/health-information/disorders/mitochondrial-disorders
Nonprogressive encephalopathy: https://www.ncbi.nlm.nih.gov/medgen/870503
Sickle disease types: https://www.cdc.gov/sickle-cell/about/index.html
Anatomic asplenia: https://www.cdc.gov/vaccines/hcp/imz-best-practices/altered-immunocompetence.html

These sources justify clinical names only. The user supplied all 52 exact Epic
phrase names. No Epic access or independent phrase-existence claim is implied.
"""
from __future__ import annotations

import re

from diagnostic_triggers import diagnosis_lines


_GAP = r"[-\s\u2010-\u2015]+"
_POSSESSIVE = r"(?:['’]s|s['’]?)?"
_DEPENDENCE = r"dependen(?:ce|cy|t)"
_GT = r"(?:gastrostomy(?:[- ]tube)?|G[- ]?tube|GT|PEG)"
_GJ = r"(?:gastrojejunostomy(?:[- ]tube)?|GJ(?:[- ]?tube)?|GJT|PEG[- ]J)"
_PN = r"(?:home\s+)?(?:(?:total\s+)?parenteral\s+nutrition|TPN|PN)"


def _tube_names(term: str) -> str:
    return (rf"{term}[- ](?:{_DEPENDENCE}|status|in\s+place|present|feedings?)"
            rf"|{_DEPENDENCE}\s+on\s+(?:an?\s+)?{term}"
            rf"|presence\s+of\s+(?:an?\s+)?{term}"
            rf"|(?:feedings?|fed|feeds)\s+(?:by|via|through)\s+(?:an?\s+)?{term}")

# id, review label, exact user-supplied token, existing note system, stated names.
_RULES = (
    ("digeorge_syndrome", "DiGeorge syndrome / 22q11.2 deletion syndrome", "ACKZDIGEORGESYNDROME", "Neurologic",
     r"DiGeorge(?:\s+syndrome)?|22q11\.2\s+(?:micro)?deletion(?:\s+syndrome)?|22q11\.2DS|velocardiofacial\s+syndrome|velo[- ]cardio[- ]facial\s+syndrome|VCFS"),
    ("charge_syndrome", "CHARGE syndrome", "ACKZCHARGESYNDROME", "Neurologic", r"CHARGE\s+(?:syndrome|association)|Hall[- ]Hittner\s+syndrome"),
    ("noonan_syndrome", "Noonan syndrome", "ACKZNOONANSYNDROME", "Neurologic", r"Noonan(?:['’]s)?\s+syndrome"),
    ("williams_syndrome", "Williams syndrome", "ACKZWILLIAMSSYNDROME", "Neurologic", r"Williams(?:[- ]Beuren)?\s+syndrome|Beuren\s+syndrome"),
    ("prader_willi_syndrome", "Prader-Willi syndrome", "ACKZPRADERWILLISYNDROME", "Neurologic", rf"Prader{_GAP}Willi(?:\s+syndrome)?|PWS"),
    ("angelman_syndrome", "Angelman syndrome", "ACKZANGELMANSYNDROME", "Neurologic", r"Angelman(?:['’]s)?\s+syndrome"),
    ("rett_syndrome", "Rett syndrome", "ACKZRETTSYNDROME", "Neurologic", r"Rett(?:['’]s)?\s+syndrome"),
    ("cornelia_de_lange_syndrome", "Cornelia de Lange syndrome", "ACKZCORNELIADELANGESYNDROME", "Neurologic", rf"(?:Cornelia\s+|Brachmann{_GAP})?de\s+Lange\s+syndrome|CdLS"),
    ("deletion_1p36_syndrome", "1p36 deletion syndrome", "ACKZ1P36DELETIONSYNDROME", "Neurologic", r"(?:chromosome\s+)?1p36\s+(?:micro)?deletion(?:\s+syndrome)?|(?:distal\s+)?monosomy\s+1p36(?:\s+syndrome)?"),
    ("tuberous_sclerosis", "Tuberous sclerosis complex", "ACKZTUBEROUSSCLEROSIS", "Neurologic", r"tuberous\s+sclerosis(?:\s+complex)?|TSC|Bourneville(?:['’]s)?\s+disease"),
    ("achondroplasia", "Achondroplasia", "ACKZACHONDROPLASIA", "Neurologic", r"achondroplasia"),
    ("osteogenesis_imperfecta", "Osteogenesis imperfecta", "ACKZOSTEOGENESISIMPERFECTA", "Neurologic", r"osteogenesis\s+imperfecta|brittle[- ]bone\s+disease"),
    ("static_encephalopathy", "Static encephalopathy", "ACKZSTATICENCEPHALOPATHY", "Neurologic", r"(?:static|non[- ]?progressive)\s+encephalopathy"),
    ("global_developmental_delay", "Global developmental delay", "ACKZGLOBALDEVELOPMENTALDELAY", "Neurologic", r"global\s+developmental\s+delay|GDD"),
    ("autism_spectrum_disorder", "Autism spectrum disorder", "ACKZAUTISMSPECTRUMDISORDER", "Neurologic", r"autism(?:\s+spectrum\s+disorder)?|autistic\s+disorder"),
    ("spinal_muscular_atrophy", "Spinal muscular atrophy", "ACKZSPINALMUSCULARATROPHY", "Neurologic", rf"spinal\s+muscular\s+atrophy|5q\s+SMA|SMA\s+type\s+(?:[0-4]|I{{1,3}}|IV)|Werdnig{_GAP}Hoffmann(?:\s+disease)?|Kugelberg{_GAP}Welander(?:\s+disease)?"),
    ("duchenne_muscular_dystrophy", "Duchenne muscular dystrophy", "ACKZDUCHENNEMUSCULARDYSTROPHY", "Neurologic", r"Duchenne(?:['’]s)?\s+(?:muscular\s+)?dystrophy|DMD"),
    ("congenital_myopathy", "Congenital myopathy", "ACKZCONGENITALMYOPATHY", "Neurologic", r"congenital\s+myopath(?:y|ies)"),
    ("mitochondrial_disease", "Mitochondrial disease", "ACKZMITOCHONDRIALDISEASE", "Neurologic", r"mitochondrial\s+(?:disease|disorder|cytopathy|myopath(?:y|ies)|encephalomyopath(?:y|ies))"),
    ("hydrocephalus", "Hydrocephalus", "ACKZHYDROCEPHALUS", "Neurologic", r"hydrocephalus"),
    ("myelomeningocele", "Myelomeningocele", "ACKZMYELOMENINGOCELE", "Neurologic", r"myelomeningoc(?:o)?ele|meningomyeloc(?:o)?ele"),
    ("neuromuscular_scoliosis", "Neuromuscular scoliosis", "ACKZNEUROMUSCULARSCOLIOSIS", "Neurologic", r"neuromuscular\s+scoliosis"),
    ("asthma", "Asthma", "ACKZASTHMA", "Respiratory", r"asthma"),
    ("obstructive_sleep_apnea", "Obstructive sleep apnea", "ACKZOBSTRUCTIVESLEEPAPNEA", "Respiratory", r"obstructive\s+sleep\s+apn(?:ea|oea)|OSA"),
    ("chronic_respiratory_failure", "Chronic respiratory failure", "ACKZCHRONICRESPIRATORYFAILURE", "Respiratory", r"chronic\s+(?:(?:hypox(?:ic|emic|aemic)|hypercapnic|hypercarbic)(?:\s+(?:and|with)\s+(?:hypox(?:ic|emic|aemic)|hypercapnic|hypercarbic))?\s+)?respiratory\s+failure"),
    ("chronic_aspiration", "Chronic aspiration", "ACKZCHRONICASPIRATION", "Respiratory", r"(?:chronic|recurrent)\s+(?:pulmonary\s+)?aspiration"),
    ("cystic_fibrosis", "Cystic fibrosis", "ACKZCYSTICFIBROSIS", "Respiratory", r"cystic\s+fibrosis|CF"),
    ("primary_ciliary_dyskinesia", "Primary ciliary dyskinesia", "ACKZPRIMARYCILIARYDYSKINESIA", "Respiratory", r"primary\s+ciliary\s+dyskinesia|Kartagener(?:['’]s)?\s+syndrome|PCD"),
    ("tetralogy_of_fallot", "Tetralogy of Fallot", "ACKZTETRALOGYOFFALLOT", "Cardiovascular", r"tetralogy\s+of\s+Fallot|Fallot(?:['’]s)?\s+tetralogy|TOF"),
    ("single_ventricle", "Single-ventricle physiology", "ACKZSINGLEVENTRICLE", "Cardiovascular", r"(?:functionally\s+)?single[- ]ventricle(?:\s+(?:physiology|anatomy|heart))?|univentricular\s+(?:heart|physiology)"),
    ("fontan_physiology", "Fontan physiology", "ACKZFONTANPHYSIOLOGY", "Cardiovascular", r"Fontan(?:\s+(?:physiology|circulation|palliation|procedure|completion|status))?"),
    ("heterotaxy_syndrome", "Heterotaxy syndrome", "ACKZHETEROTAXYSYNDROME", "Cardiovascular", r"heterotaxy(?:\s+syndrome)?|situs\s+ambiguus"),
    ("cardiomyopathy", "Cardiomyopathy", "ACKZCARDIOMYOPATHY", "Cardiovascular", r"cardiomyopath(?:y|ies)"),
    ("gastrostomy_dependence", "Gastrostomy dependence", "ACKZGASTROSTOMYDEPENDENCE", "FEN / GI", _tube_names(_GT)),
    ("gastrojejunostomy_dependence", "Gastrojejunostomy dependence", "ACKZGASTROJEJUNOSTOMYDEPENDENCE", "FEN / GI", _tube_names(_GJ)),
    ("gerd", "Gastroesophageal reflux disease", "ACKZGERD", "FEN / GI", r"gastro[- ]?(?:esophageal|oesophageal)\s+reflux\s+disease|GERD|GORD"),
    ("short_bowel_syndrome", "Short bowel syndrome", "ACKZSHORTBOWELSYNDROME", "FEN / GI", r"short[- ](?:bowel|gut)(?:\s+syndrome)?"),
    ("parenteral_nutrition_dependence", "Parenteral nutrition dependence", "ACKZPARENTERALNUTRITIONDEPENDENCE", "FEN / GI", rf"{_PN}[- ]{_DEPENDENCE}|{_DEPENDENCE}\s+on\s+{_PN}|(?:long[- ]term|chronic)\s+(?:current\s+)?(?:use\s+of\s+)?{_PN}"),
    ("hirschsprung_disease", "Hirschsprung disease", "ACKZHIRSCHSPRUNGSDISEASE", "FEN / GI", r"Hirschsprung(?:['’]s|s)?(?:\s+disease)?|(?:aganglionic|congenital)\s+megacolon"),
    ("neurogenic_bowel", "Neurogenic bowel", "ACKZNEUROGENICBOWEL", "FEN / GI", r"neurogenic\s+bowel(?:\s+dysfunction)?"),
    ("chronic_kidney_disease", "Chronic kidney disease", "ACKZCHRONICKIDNEYDISEASE", "FEN / GI", r"chronic\s+(?:kidney\s+disease|renal\s+(?:disease|failure|insufficiency))|CKD"),
    ("end_stage_renal_disease", "End-stage renal disease", "ACKZENDSTAGERENALDISEASE", "FEN / GI", r"end[- ]stage\s+(?:renal|kidney)\s+(?:disease|failure)|ESRD|ESKD"),
    ("neurogenic_bladder", "Neurogenic bladder", "ACKZNEUROGENICBLADDER", "FEN / GI", r"neurogenic\s+bladder(?:\s+dysfunction)?"),
    ("hypopituitarism", "Hypopituitarism", "ACKZHYPOPITUITARISM", "FEN / GI", r"(?:pan)?hypopituitarism|pituitary\s+insufficiency"),
    ("type1_diabetes", "Type 1 diabetes mellitus", "ACKZTYPE1DIABETES", "FEN / GI", r"type[- ]?(?:1|I)\s+diabetes(?:\s+mellitus)?|diabetes\s+mellitus\s+(?:type[- ]?)?(?:1|I)|T1DM|T1D|DM1"),
    ("congenital_adrenal_hyperplasia", "Congenital adrenal hyperplasia", "ACKZCONGENITALADRENALHYPERPLASIA", "FEN / GI", r"congenital\s+adrenal\s+hyperplasia|21[- ]hydroxylase\s+deficiency|CAH"),
    ("sickle_cell_disease", "Sickle cell disease", "ACKZSICKLECELLDISEASE", "Hematology", r"sickle[- ]cell(?:/Hb[- ]?C)?\s+(?:disease|an(?:ae|e)mia|thalass(?:ae|e)mia)|Hb[- ]?(?:SS|SC)\s+disease|HbSS|HbSC|(?:hemoglobin|haemoglobin)\s+(?:SS|SC)\s+disease|(?:hemoglobin|haemoglobin|Hb)\s*S\s*[- ]?beta\s*[- ]?thalass(?:ae|e)mia\s+disease|SCD"),
    ("primary_immunodeficiency", "Primary immunodeficiency", "ACKZPRIMARYIMMUNODEFICIENCY", "Infectious Disease", r"primary\s+immun(?:o|e\s+)deficiency(?:\s+(?:disease|disorder))?|inborn\s+errors?\s+of\s+immunity"),
    ("asplenia", "Asplenia", "ACKZASPLENIA", "Infectious Disease", r"asplenia|(?:congenital|functional|acquired)\s+absence\s+of\s+(?:the\s+)?spleen|post[- ]splenectomy\s+status|(?:status\s+post|s/p)\s+(?:total\s+)?splenectomy"),
    ("hemophilia", "Hemophilia", "ACKZHEMOPHILIA", "Hematology", r"h(?:ae|e)mophilia(?:\s+[AB])?|Christmas\s+disease|congenital\s+factor\s+(?:VIII|IX|8|9)\s+deficiency"),
    ("kidney_transplant_status", "Kidney transplant status", "ACKZKIDNEYTRANSPLANTSTATUS", "FEN / GI", r"(?:kidney|renal)\s+transplant(?:ation|ed)?(?:\s+(?:status|recipient))?|transplanted\s+kidney"),
    ("hematopoietic_stem_cell_transplant_status", "Hematopoietic stem cell transplant status", "ACKZHEMATOPOIETICSTEMCELLTRANSPLANTSTATUS", "Hematology", r"(?:h(?:ae|e)matopoietic\s+stem[- ]cell|bone[- ]marrow|peripheral\s+blood\s+stem[- ]cell|cord[- ]blood)\s+transplant(?:ation)?(?:\s+(?:status|recipient))?|(?:allogeneic|autologous)\s+stem[- ]cells?\s+transplant(?:ation)?(?:\s+status)?|stem[- ]cells?\s+transplant(?:ation)?\s+status|HSCT(?:\s+status)?|BMT(?:\s+status)?|PBSCT(?:\s+status)?"),
)

CHRONIC_PHRASE_CATALOG = tuple(
    {"id": key, "label": label, "phrase": phrase, "verified": True,
     "system": system, "inline_plan": ""}
    for key, label, phrase, system, _ in _RULES
)
_PATTERNS = {key: re.compile(r"(?<![\w])(?:" + pattern.replace("[- ]", r"[-\s\u2010-\u2015]") + r")(?![\w])", re.I)
             for key, _, _, _, pattern in _RULES}
_ABBREVIATIONS = {
    "vcfs", "pws", "cdls", "tsc", "gdd", "dmd", "osa", "cf", "pcd", "tof", "gerd", "gord",
    "ckd", "esrd", "eskd", "t1dm", "t1d", "dm1", "cah", "hbss", "hbsc", "scd",
}
_FAMILY = re.compile(r"\b(?:family\s+(?:history|hx)|FHx|maternal|paternal|mother|father|parents?|sibling|brother|sister|cousin|aunt|uncle|grandmother|grandfather|grandparent)\b", re.I)
_PATIENT_RESET = re.compile(r"\b(?:patient|this\s+(?:infant|child))\s+(?:has|with|is|was|born|diagnosed)\b", re.I)
_NEGATIVE = re.compile(r"\b(?:no|without|negative\s+for|absence\s+of|denies|denied|ruled\s+out|not\s+(?:diagnosed\s+with|consistent\s+with|present)|does\s+not\s+have)\b", re.I)
_UNCERTAIN = re.compile(r"\b(?:possible|possibly|suspected|suspect|concern\s+for|rule[- ]out|r/o|evaluat(?:e|ed|ion|ing)\s+for|question\s+of|cannot\s+exclude|may\s+(?:have|need|require)|differential|uncertain|unconfirmed|testing\s+for|work[- ]?up\s+for)\b|\?", re.I)
_RISK = re.compile(r"\b(?:at\s+risk\s+(?:for|of)|risk\s+(?:for|of)|screen(?:ing|ed)?\s+(?:for|positive\s+for)|carrier\s+(?:of|for)|trait\s+(?:of|for))\b", re.I)
_PLANNED = re.compile(r"\b(?:candidate|candidacy|evaluation|evaluate|evaluated|consider(?:ed|ing)?|planned|planning|scheduled|awaiting|awaits|await|pending|listed|listing|waitlist(?:ed)?|pre[- ]?transplant|pre[- ]?Fontan|future)\b", re.I)
_TRANSPLANTS = {"kidney_transplant_status", "hematopoietic_stem_cell_transplant_status"}
_TUBES = {"gastrostomy_dependence", "gastrojejunostomy_dependence"}
_BARE_TUBES = {
    "gastrostomy_dependence": re.compile(r"(?<!\w)" + _GT + r"(?!\w)", re.I),
    "gastrojejunostomy_dependence": re.compile(r"(?<!\w)" + _GJ + r"(?!\w)", re.I),
}
_STATUS_CONTEXT = re.compile(r"\b(?:status\s+post|s/p|h/o|history\s+of|post[- ]?|received|underwent|recipient|transplanted|completed)\b", re.I)
_CODE = re.compile(r"[A-TV-Z][0-9][0-9A-Z](?:\.?[A-Z0-9]{1,4})?", re.I)
_ADMIN_TAG = re.compile(r"(?:CMS|HHS|HCC|RAF)(?:[-/\s]+(?:CMS|HHS|HCC|RAF|\d+))*", re.I)


def _after_context(key: str, text: str) -> str:
    """Look past a repeated alias or billing annotation to its qualifier."""
    while True:
        text = text.lstrip(" \t,:-\u2010\u2011\u2012\u2013\u2014\u2015")
        bracket = re.match(r"^[([]([^\]\)]+)[)\]]", text)
        if bracket and (_PATTERNS[key].fullmatch(bracket[1].strip())
                        or _CODE.fullmatch(bracket[1].strip())
                        or _ADMIN_TAG.fullmatch(bracket[1].strip())):
            text = text[bracket.end():]
            continue
        if text.startswith("/"):
            alias_text = text[1:].lstrip()
            alias = _PATTERNS[key].match(alias_text)
            if alias:
                text = alias_text[alias.end():]
                continue
        code = re.match(r"^([A-TV-Z][0-9][0-9A-Z](?:\.?[A-Z0-9]{1,4})?)(?=$|[\s,):])", text, re.I)
        if code:
            text = text[code.end():]
            continue
        return re.sub(r"^[\s,:()\-]+", "", text)


def _scoped_before(line: str, match: re.Match) -> str:
    before = _PATIENT_RESET.split(line[:match.start()])[-1]
    before = re.split(r"\b(?:now|currently|new\s+onset)\b", before, flags=re.I)[-1]
    # "Asthma without status asthmaticus and CKD" does not negate CKD.
    # Preserve an initial "no" across a negative list such as "no asthma or CKD".
    negatives = list(_NEGATIVE.finditer(before))
    if negatives:
        last = negatives[-1]
        prior_name = any(p.search(before[:last.start()]) for p in _PATTERNS.values())
        connectors = list(re.finditer(r",|\b(?:and|or)\b", before[last.end():], re.I))
        if prior_name and connectors:
            before = before[last.end() + connectors[-1].end():]
    return before


def _abbreviation_context(line: str, match: re.Match) -> bool:
    """Do not interpret a measurement, gene mention, or workflow acronym as a diagnosis."""
    if match.group().casefold() not in _ABBREVIATIONS:
        return True
    before, after = line[:match.start()], line[match.end():]
    if re.match(r"\s*(?:=|:)?\s*\d+(?:\.\d+)?\s*(?:%|mm|cm|mg|msec|sec|/|$)", after, re.I):
        return False
    if re.search(r"\b(?:gene|variant|mutation|testing|assay|titer|titre|monitor|monitoring|train[- ]of[- ]four|complement[- ]fixation)\b", before + " " + after, re.I):
        return False
    # A listed diagnosis can include its stage, subtype, severity or clinical
    # qualifier. Other arbitrary prose after a bare abbreviation is insufficient.
    if re.fullmatch(r"\s*[().,:!\s]*", before + after):
        return True
    return bool(re.search(r"(?:^|[,(/]|\b(?:diagnosis|dx|with|has|history\s+of|hx\s+of|h/o|known|confirmed|possible|suspected|no|without|for|and|or))\s*:?\s*$", before, re.I)
                and (not after.strip() or re.match(r"\s*(?:$|[,/)(\[\].:!?]|\band\b|\bor\b|\bwith\b|\bwithout\b|\bstage\b|\btype\b|\bcarrier\b|\btrait\b|\bis\b|\bwas\b|\bnot\b|\bruled\b|\bresolved\b)", after, re.I)))


def chronic_match_spans(key: str, line: str) -> list[re.Match]:
    """Return bounded name matches with safe abbreviation context, without assertion inference."""
    if not isinstance(line, str) or key not in _PATTERNS:
        return []
    matches = [match for match in _PATTERNS[key].finditer(line) if _abbreviation_context(line, match)]
    if key in _BARE_TUBES:
        for match in _BARE_TUBES[key].finditer(line):
            if any(found.start() <= match.start() and found.end() >= match.end() for found in matches):
                continue
            # "No G-tube" and "GJ tube removed" can contradict nursing
            # evidence. A bare tube or procedure name alone is never positive.
            if _assertion(key, line, match) != "positive":
                matches.append(match)
    return matches


def _assertion(key: str, line: str, match: re.Match) -> str:
    before = _scoped_before(line, match)
    after = _after_context(key, line[match.end():])
    if (key in _TRANSPLANTS and re.search(r"\bstatus\b", match.group(), re.I)
            and re.match(r"\s*[,;]\s*evaluat(?:ion|e|ed)\s+for\s+(?!.*\btransplant\b)", line[match.end():], re.I)):
        # A separate evaluation for an unrelated problem does not qualify the
        # already explicit transplant-status diagnosis.
        after = ""
    family_after = re.sub(r"^(?:(?:in|of|affecting)\s+)?(?:the\s+)?(?:patient['’]s\s+)?", "", after, flags=re.I)
    if _FAMILY.search(before) or _FAMILY.match(family_after):
        return "risk"
    if (_NEGATIVE.search(before)
            or re.search(r"\bnon[-\s]+$", before, re.I)
            or re.search(r"\bnot\s+(?:an?\s+)?$", before, re.I)
            or re.match(r"(?:(?:is|was|has\s+been)\s+)?(?:ruled\s+out|excluded|absent|not\s+present|not\s+diagnosed|negative|no|none)\b", after, re.I)):
        return "negative"
    if (_RISK.search(before)
            or re.search(r"\b(?:screening|newborn\s+screen|carrier|trait)\s+(?:status\s+)?(?:for\s+|of\s+)?$", before, re.I)
            or re.search(r"\b(?:carrier|trait)\s*\(\s*$", before, re.I)
            or re.match(r"(?:(?:is|was)\s+)?(?:carrier|trait|screen(?:ing)?|risk)\b", after, re.I)):
        return "risk"
    if (re.search(r"\b(?:resolved|no\s+longer|remote)\b", before, re.I)
            or re.match(r"(?:(?:is|was|has)\s+)?(?:resolved|historical|remote|in\s+the\s+past)\b", after, re.I)):
        return "history"
    if key in _TUBES or key == "parenteral_nutrition_dependence":
        if (re.search(r"\b(?:removed|takedown|taken\s+down|reversed|discontinued|weaned\s+off|no\s+longer)\b", before, re.I)
                or re.match(r"(?:(?:tube|is|was|has\s+been|after)\s+)?(?:removed|takedown|taken\s+down|reversed|discontinued|no\s+longer)\b", after, re.I)):
            return "history"
        if _PLANNED.search(before) or re.match(r"(?:is\s+)?(?:planned|scheduled|pending)\b", after, re.I):
            return "risk"
    if (_UNCERTAIN.search(before)
            or re.match(r"(?:\?|(?:(?:is|was)\s+)?(?:unlikely|unconfirmed|not\s+confirmed|not\s+ruled\s+out|cannot\s+be\s+ruled\s+out|possible|suspected|test(?:ing)?|work[- ]?up|evaluation)\b)", after, re.I)):
        return "uncertain"
    if re.search(r"\b(?:gene|variant|mutation)\b", before + " " + after, re.I):
        # A gene/variant mention alone cannot establish the syndrome, even if
        # its expanded name appears beside the gene. An explicit diagnosis can.
        if not re.search(r"\b(?:diagnosed\s+with|confirmed\s+diagnosis\s+of|known\s+diagnosis\s+of)\b", before, re.I):
            return "uncertain"
    if key in _TRANSPLANTS or key == "fontan_physiology":
        complete = (bool(_STATUS_CONTEXT.search(before))
                    or bool(re.search(r"\b(?:status|recipient|transplanted|physiology|circulation)\b", match.group(), re.I))
                    or bool(re.match(r"(?:status|recipient|completed|in\s+\d{4}|\d{4}|on\s+\d{1,2}/\d{1,2}/\d{2,4})\b", after, re.I)))
        planned_after = _PLANNED.search(re.split(r"[,;]|\band\b", after, maxsplit=1, flags=re.I)[0])
        # An established transplant status is not undone by an unrelated
        # subsequent "evaluation for fever". A candidate/planned transplant is.
        if planned_after and complete and re.match(r"evaluat(?:ion|e|ed)\s+for\s+(?!.*\b(?:transplant|Fontan)\b)", after, re.I):
            planned_after = None
        if (_PLANNED.search(before) or planned_after
                or re.search(r"\bdonor\s+(?:for|of)\s*$", before, re.I)
                or re.match(r"donor\b", after, re.I)):
            return "risk"
        if key == "fontan_physiology" and re.search(r"\bhemi[- ]?$", before, re.I):
            return "risk"
        if key == "hematopoietic_stem_cell_transplant_status" and re.search(r"\b(?:mesenchymal|stromal|non[- ]?h(?:ae|e)matopoietic)\b", before + " " + after, re.I):
            return "risk"
        if not complete:
            return "uncertain"
    if key == "asplenia" and re.search(r"\bpartial\b", before + " " + after, re.I):
        return "uncertain"
    # Unlike an acute finding, an established patient's history of a chronic
    # condition remains evidence. No source diagnosis is edited or synthesized.
    return "positive"


def chronic_diagnosis_records(sheet: dict, settings: dict | None = None) -> list[dict]:
    """Read diagnosis evidence once per ID, state and source line."""
    if not isinstance(sheet, dict):
        return []
    warnings = sheet.get("import_warnings", {})
    if not isinstance(warnings, dict) or "a" in warnings:
        return []
    records = []
    seen = set()
    fields = sheet.get("fields", {})
    if not isinstance(fields, dict):
        return []
    # Preserve the shared family-header behavior while recognizing additional
    # explicit patient-history headings locally, without changing other rules.
    fields = {key: re.sub(
        r"^\s*(?:past\s+medical\s+history|personal\s+history|patient\s+problem\s+list|patient\s+diagnoses|active\s+problem\s+list)\s*:\s*$",
        "PMH:", value, flags=re.I | re.M) if isinstance(value, str) else value
        for key, value in fields.items()}
    for line in diagnosis_lines({"fields": fields}, settings):
        for key, _, _, _, _ in _RULES:
            for match in chronic_match_spans(key, line):
                state = _assertion(key, line, match)
                signature = (key, state, line)
                if signature not in seen:
                    records.append({"id": key, "state": state, "line": line})
                    seen.add(signature)
    return records

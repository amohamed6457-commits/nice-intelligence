"""The condition vocabulary and the query expansion behind the condition search."""
import re
from hta_outcomes import _fold, _text


# ── Search: English terms → the German / French the records are written in ───
# G-BA and HAS describe conditions in German and French, so an English search
# for 'breast cancer' found 3 of the ~50 G-BA breast-cancer assessments
# ('Mammakarzinom'). Each entry has triggers (what a user might type — any
# language, abbreviations included) and the terms searched for in each
# language. The longest trigger in a query wins and consumes its words, so
# 'chronic lymphocytic leukaemia' is the CLL entry, not CLL plus every
# leukaemia, and 'small cell lung cancer' isn't swallowed by 'lung'. Terms
# are accent-free (_fold) and match at a word start ('myelom' also finds
# 'Myeloms'); terms of four letters or fewer must be whole words; a term
# starting 're:' is a regular expression (used to keep 'non-Hodgkin' out of
# Hodgkin, or pulmonary hypertension out of hypertension). Add rows freely.

CONDITION_TERMS = [
    # ── Oncology: specific entries before the family they belong to
    {"label": "Triple-negative breast cancer",
     "triggers": ["tnbc", "triple negative breast", "triple-negative breast"],
     "en": ["triple-negative", "triple negative", "tnbc"],
     "de": ["triple-negativ", "tnbc"], "fr": ["triple negatif", "triple-negatif", "tnbc"]},
    {"label": "Breast cancer",
     "triggers": ["breast cancer", "breast carcinoma", "breast", "mbc", "her2-positive breast",
                  "her2 positive breast", "hr-positive breast"],
     "en": ["breast cancer", "breast carcinoma"], "de": ["mammakarzinom", "brustkrebs"],
     "fr": ["cancer du sein", "cancers du sein", "carcinome mammaire", "cancer mammaire"]},
    {"label": "Non-small cell lung cancer",
     "triggers": ["nsclc", "non-small cell lung cancer", "non small cell lung cancer",
                  "non-small-cell lung cancer", "non-small cell", "non small cell"],
     "en": ["nsclc", "non-small cell lung", "non-small-cell lung", "non small cell lung"],
     "de": ["nsclc", "nicht-kleinzellig", "nicht kleinzellig"],
     "fr": ["cbnpc", "non a petites cellules"]},
    {"label": "Small cell lung cancer",
     "triggers": ["sclc", "small cell lung cancer", "small-cell lung cancer", "small cell lung"],
     "en": ["sclc", r"re:(?<!non-)(?<!non )small[- ]cell lung"],
     "de": ["sclc", r"re:(?<!nicht-)(?<!nicht )kleinzellig"],
     "fr": ["cbpc", r"re:(?<!non )a petites cellules"]},
    {"label": "Lung cancer",
     "triggers": ["lung cancer", "lung carcinoma", "lung tumour", "lung tumor"],
     "en": ["lung cancer", "lung carcinoma", "nsclc", "sclc"],
     "de": ["lungenkarzinom", "bronchialkarzinom", "lungenkrebs", "nsclc", "sclc"],
     "fr": ["cancer bronchique", "cancer du poumon", "cancer pulmonaire", "cbnpc", "cbpc",
            "cancer de l'appareil respiratoire"]},
    {"label": "Multiple myeloma", "triggers": ["myeloma", "multiple myeloma", "mm"],
     "en": ["myeloma"], "de": ["myelom"], "fr": ["myelome"]},
    {"label": "Melanoma", "triggers": ["melanoma"], "en": ["melanoma"], "de": ["melanom"],
     "fr": ["melanome"]},
    {"label": "Prostate cancer",
     "triggers": ["prostate cancer", "prostate", "mcrpc", "crpc", "mhspc", "nmcrpc"],
     "en": ["prostate cancer", "prostate carcinoma", "mcrpc", "crpc", "mhspc"],
     "de": ["prostatakarzinom", "prostatakrebs"],
     "fr": ["cancer de la prostate", "cancers de la prostate", "adenocarcinome de la prostate",
            "carcinome de la prostate"]},
    {"label": "Colorectal cancer",
     "triggers": ["colorectal", "colorectal cancer", "bowel cancer", "colon cancer",
                  "rectal cancer", "crc", "mcrc"],
     "en": ["colorectal", "colon cancer", "rectal cancer", "mcrc"],
     "de": ["kolorektal", "kolonkarzinom", "rektumkarzinom", "darmkrebs"],
     "fr": ["colorectal", "cancer du colon", "cancer du rectum"]},
    {"label": "Renal cell carcinoma",
     "triggers": ["renal cell", "renal cell carcinoma", "kidney cancer", "rcc"],
     "en": ["renal cell", "rcc"], "de": ["nierenzellkarzinom"],
     "fr": ["cancer du rein", "carcinome renal", "carcinome a cellules renales"]},
    {"label": "Urothelial / bladder cancer",
     "triggers": ["urothelial", "urothelial carcinoma", "bladder cancer"],
     "en": ["urothelial", "bladder cancer"],
     "de": ["urothelkarzinom", "harnblasenkarzinom", "blasenkarzinom"],
     "fr": ["urothelial", "cancer de la vessie"]},
    {"label": "Ovarian cancer", "triggers": ["ovarian", "ovarian cancer"],
     "en": ["ovarian cancer", "ovarian carcinoma"], "de": ["ovarialkarzinom", "eierstockkrebs"],
     "fr": ["cancer de l'ovaire", "cancers de l'ovaire", "carcinome de l'ovaire",
            "cancer ovarien", "carcinome ovarien"]},
    {"label": "Endometrial cancer", "triggers": ["endometrial", "endometrial cancer"],
     "en": ["endometrial cancer", "endometrial carcinoma"], "de": ["endometriumkarzinom"],
     "fr": ["cancer de l'endometre", "carcinome de l'endometre"]},
    {"label": "Cervical cancer", "triggers": ["cervical cancer"], "en": ["cervical cancer"],
     "de": ["zervixkarzinom"], "fr": ["cancer du col de l'uterus", "col de l'uterus"]},
    {"label": "Gastric / oesophageal cancer",
     "triggers": ["gastric", "gastric cancer", "stomach cancer", "gastro-oesophageal",
                  "gastroesophageal", "gej", "oesophageal", "esophageal", "oesophageal cancer",
                  "esophageal cancer"],
     "en": ["gastric cancer", "gastric adenocarcinoma", "stomach cancer", "oesophageal cancer",
            "esophageal cancer", "gastroesophageal junction", "gastro-oesophageal junction"],
     "de": ["magenkarzinom", "adenokarzinom des magens", "karzinom des magens",
            "osophaguskarzinom", "karzinom des osophagus", "plattenepithelkarzinom des osophagus",
            "gastroosophagealen ubergangs"],
     "fr": ["cancer de l'estomac", "cancer gastrique", "adenocarcinome gastrique",
            "cancer de l'oesophage", "carcinome epidermoide de l'oesophage",
            "jonction oesogastrique", "jonction oeso-gastrique"]},
    {"label": "Liver cancer (HCC)",
     "triggers": ["hepatocellular", "hepatocellular carcinoma", "hcc", "liver cancer"],
     "en": ["hepatocellular", "hcc", "liver cancer"],
     "de": ["hepatozellular", "leberzellkarzinom"], "fr": ["hepatocellulaire", "chc"]},
    {"label": "Primary biliary cholangitis",
     "triggers": ["primary biliary cholangitis", "primary biliary cirrhosis", "pbc"],
     "en": ["primary biliary cholangitis", "primary biliary cirrhosis", "pbc"],
     "de": ["primar biliare cholangitis", "primare biliare cholangitis", "pbc"],
     "fr": ["cholangite biliaire primitive", "cirrhose biliaire primitive", "cbp"]},
    {"label": "Biliary tract cancer",
     "triggers": ["biliary", "biliary tract cancer", "biliary cancer", "cholangiocarcinoma",
                  "bile duct cancer"],
     "en": ["biliary tract cancer", "biliary cancer", "cholangiocarcinoma", "bile duct cancer"],
     "de": ["cholangiokarzinom", "gallengangskarzinom", "biliares karzinom",
            "karzinom der gallenwege", "gallenwegskarzinom"],
     "fr": ["cancer des voies biliaires", "cancers des voies biliaires", "cholangiocarcinome",
            "carcinome des voies biliaires"]},
    {"label": "Pancreatic cancer", "triggers": ["pancreatic", "pancreatic cancer"],
     "en": ["pancreatic cancer", "pancreatic adenocarcinoma", "pancreatic ductal"],
     "de": ["pankreaskarzinom", "adenokarzinom des pankreas", "karzinom des pankreas"],
     "fr": ["cancer du pancreas", "adenocarcinome du pancreas", "adenocarcinome pancreatique",
            "adenocarcinome canalaire pancreatique"]},
    {"label": "Head and neck cancer",
     "triggers": ["head and neck", "head and neck cancer", "hnscc", "scchn"],
     "en": ["head and neck", "hnscc", "scchn"], "de": ["kopf-hals", "kopf- und hals"],
     "fr": ["tete et du cou", "voies aerodigestives superieures"]},
    {"label": "Thyroid cancer", "triggers": ["thyroid cancer"],
     "en": ["thyroid cancer", "thyroid carcinoma"],
     "de": ["schilddrusenkarzinom", "schilddrusenneoplasie"],
     "fr": ["cancer de la thyroide", "carcinome thyroidien", "cancer thyroidien"]},
    {"label": "Brain tumours",
     "triggers": ["glioma", "glioblastoma", "brain tumour", "brain tumor"],
     "en": ["glioma", "glioblastoma", "brain tumour", "brain tumor"],
     "de": ["gliom", "glioblastom"], "fr": ["gliome", "glioblastome"]},
    {"label": "Chronic lymphocytic leukaemia",
     "triggers": ["cll", "chronic lymphocytic", "chronic lymphocytic leukaemia",
                  "chronic lymphocytic leukemia"],
     "en": ["chronic lymphocytic", "cll"],
     "de": ["chronische lymphatische leukamie", "chronisch lymphatische leukamie", "cll"],
     "fr": ["leucemie lymphoide chronique", "llc"]},
    {"label": "Acute myeloid leukaemia",
     "triggers": ["aml", "acute myeloid", "acute myeloid leukaemia", "acute myeloid leukemia"],
     "en": ["acute myeloid", "aml"],
     "de": ["akute myeloische leukamie", "leukamie, myeloische, akute", "aml"],
     "fr": ["leucemie aigue myeloide", "lam"]},
    {"label": "Chronic myeloid leukaemia",
     "triggers": ["cml", "chronic myeloid", "chronic myeloid leukaemia",
                  "chronic myeloid leukemia"],
     "en": ["chronic myeloid", "cml"], "de": ["chronische myeloische leukamie", "cml"],
     "fr": ["leucemie myeloide chronique", "lmc"]},
    {"label": "Acute lymphoblastic leukaemia",
     "triggers": ["acute lymphoblastic", "acute lymphocytic", "acute lymphoblastic leukaemia",
                  "acute lymphoblastic leukemia", "b-all", "t-all"],
     "en": ["acute lymphoblastic", "acute lymphocytic"],
     "de": ["akute lymphatische leukamie", "akute lymphoblastische leukamie",
            "lymphatische b-zell-leukamie", "b-zell-vorlaufer"],
     "fr": ["leucemie aigue lymphoblastique", "lal"]},
    {"label": "Leukaemia", "triggers": ["leukaemia", "leukemia"],
     "en": ["leukaemia", "leukemia"], "de": ["leukamie"], "fr": ["leucemie"]},
    {"label": "Diffuse large B-cell lymphoma",
     "triggers": ["dlbcl", "diffuse large b", "diffuse large b-cell lymphoma",
                  "diffuse large b cell lymphoma"],
     "en": ["diffuse large b", "dlbcl"], "de": ["grosszellig", "dlbcl"],
     "fr": ["grandes cellules b", "grande cellule b", "ldgcb"]},
    {"label": "Follicular lymphoma", "triggers": ["follicular", "follicular lymphoma", "fl"],
     "en": ["follicular lymphoma"], "de": ["follikulares lymphom", "follikulares b-zell"],
     "fr": ["lymphome folliculaire"]},
    {"label": "Mantle cell lymphoma",
     "triggers": ["mantle cell", "mantle cell lymphoma", "mcl"],
     "en": ["mantle cell"], "de": ["mantelzell"], "fr": ["cellules du manteau"]},
    {"label": "Non-Hodgkin lymphoma", "triggers": ["non-hodgkin", "non hodgkin", "nhl"],
     "en": ["non-hodgkin", "non hodgkin"], "de": ["non-hodgkin"],
     "fr": ["non hodgkinien", "non-hodgkinien", "lnh"]},
    {"label": "Hodgkin lymphoma",
     "triggers": ["hodgkin", "hodgkin lymphoma", "hodgkin's lymphoma", "classical hodgkin"],
     "en": [r"re:(?<!non-)(?<!non )hodgkin"], "de": [r"re:(?<!non-)(?<!non )hodgkin"],
     "fr": [r"re:(?<!non-)(?<!non )hodgkin"]},
    {"label": "Lymphoma", "triggers": ["lymphoma"], "en": ["lymphoma"], "de": ["lymphom"],
     "fr": ["lymphome"]},
    {"label": "Sarcoma / GIST", "triggers": ["sarcoma", "gist"], "en": ["sarcoma", "gist"],
     "de": ["sarkom", "stromatumor"], "fr": ["sarcome", "tumeurs stromales"]},
    {"label": "Solid tumours (tumour-agnostic)",
     "triggers": ["solid tumour", "solid tumor", "solid tumours", "solid tumors", "ntrk"],
     "en": ["solid tumour", "solid tumor", "ntrk"], "de": ["solide tumor", "ntrk"],
     "fr": ["tumeurs solides", "ntrk"]},
    {"label": "Bone metastases",
     "triggers": ["bone metastases", "bone metastasis", "skeletal-related"],
     "en": ["bone metastases", "skeletal-related"],
     "de": ["knochenmetastasen", "skelettbezogen"], "fr": ["metastases osseuses"]},
    # ── Metabolic, infectious, neurological, immune and other
    {"label": "Type 1 diabetes",
     "triggers": ["type 1 diabetes", "type 1 diabetes mellitus", "t1d", "t1dm"],
     "en": ["type 1 diabetes"],
     "de": ["diabetes mellitus typ 1", "typ-1-diabetes", "typ 1 diabetes"],
     "fr": ["diabete de type 1"]},
    {"label": "Type 2 diabetes",
     "triggers": ["type 2 diabetes", "type 2 diabetes mellitus", "t2dm", "t2d"],
     "en": ["type 2 diabetes"],
     "de": ["diabetes mellitus typ 2", "typ-2-diabetes", "typ 2 diabetes"],
     "fr": ["diabete de type 2"]},
    {"label": "Diabetes", "triggers": ["diabetes"], "en": ["diabetes"], "de": ["diabetes"],
     "fr": ["diabete"]},
    {"label": "Obesity", "triggers": ["obesity", "weight management", "overweight"],
     "en": ["obesity", "weight management"], "de": ["adipositas", "ubergewicht"],
     "fr": ["obesite", "surpoids"]},
    {"label": "Cystic fibrosis", "triggers": ["cystic fibrosis", "cf"],
     "en": ["cystic fibrosis"], "de": ["zystische fibrose", "mukoviszidose"],
     "fr": ["mucoviscidose"]},
    {"label": "HIV", "triggers": ["hiv"], "en": ["hiv"], "de": ["hiv"], "fr": ["vih", "hiv"]},
    {"label": "Hepatitis C", "triggers": ["hepatitis c", "hcv"], "en": ["hepatitis c", "hcv"],
     "de": ["hepatitis c", "hcv"], "fr": ["hepatite c", "vhc"]},
    {"label": "Hepatitis B / D",
     "triggers": ["hepatitis b", "hepatitis d", "hepatitis delta", "hbv", "hdv"],
     "en": ["hepatitis b", "hepatitis d", "hepatitis delta", "hbv", "hdv"],
     "de": ["hepatitis b", "hepatitis d", "hepatitis delta"],
     "fr": ["hepatite b", "hepatite d", "hepatite delta", "vhb"]},
    {"label": "COVID-19", "triggers": ["covid", "covid-19", "sars-cov-2"],
     "en": ["covid", "sars-cov-2"], "de": ["covid", "coronavirus"], "fr": ["covid"]},
    {"label": "RSV", "triggers": ["rsv", "respiratory syncytial"],
     "en": ["rsv", "respiratory syncytial"], "de": ["rsv", "synzytial"],
     "fr": ["vrs", "virus respiratoire syncytial"]},
    {"label": "Bacterial infections",
     "triggers": ["bacterial infection", "bacterial infections", "antibiotic", "antibiotics",
                  "pneumonia"],
     "en": ["bacterial infection", "antibiotic", "pneumonia"],
     "de": ["bakterielle infektion", "pneumonie", "antibiot"],
     "fr": ["infection bacterienne", "infections bacteriennes", "antibiot", "pneumonie"]},
    {"label": "Vaccines",
     "triggers": ["vaccine", "vaccines", "vaccination", "immunisation", "immunization"],
     "en": ["vaccine", "vaccination"], "de": ["impfstoff", "impfung", "immunisierung"],
     "fr": ["vaccin"]},
    {"label": "Multiple sclerosis",
     "triggers": ["multiple sclerosis", "relapsing multiple sclerosis", "ms", "rrms"],
     "en": ["multiple sclerosis", "rrms"], "de": ["multiple sklerose", "multipler sklerose"],
     "fr": ["sclerose en plaques"]},
    {"label": "Epilepsy", "triggers": ["epilepsy", "seizure", "seizures", "dravet", "lennox"],
     "en": ["epilepsy", "seizure", "dravet", "lennox"],
     "de": ["epilepsie", "anfall", "anfalle", "dravet", "lennox"],
     "fr": ["epilepsie", "dravet", "lennox"]},
    {"label": "Migraine", "triggers": ["migraine"], "en": ["migraine"], "de": ["migrane"],
     "fr": ["migraine"]},
    {"label": "Alzheimer's / dementia", "triggers": ["alzheimer", "alzheimer's", "dementia"],
     "en": ["alzheimer", "dementia"], "de": ["alzheimer", "demenz"],
     "fr": ["alzheimer", "demence"]},
    {"label": "Parkinson's disease", "triggers": ["parkinson", "parkinson's"],
     "en": ["parkinson"], "de": ["parkinson"], "fr": ["parkinson"]},
    {"label": "Spinal muscular atrophy", "triggers": ["spinal muscular atrophy", "sma"],
     "en": ["spinal muscular atrophy"],
     "de": ["spinale muskelatrophie", "spinaler muskelatrophie"],
     "fr": ["amyotrophie spinale"]},
    {"label": "Duchenne muscular dystrophy", "triggers": ["duchenne", "dmd"],
     "en": ["duchenne"], "de": ["duchenne"], "fr": ["duchenne"]},
    {"label": "Myasthenia gravis", "triggers": ["myasthenia", "myasthenia gravis"],
     "en": ["myasthenia"], "de": ["myasthenia", "myasthenie"], "fr": ["myasthenie"]},
    {"label": "Depression",
     "triggers": ["depression", "depressive", "major depressive disorder", "mdd"],
     "en": ["depression", "depressive"], "de": ["depression", "depressive"],
     "fr": ["depression", "depressif"]},
    {"label": "Schizophrenia", "triggers": ["schizophrenia"], "en": ["schizophrenia"],
     "de": ["schizophrenie"], "fr": ["schizophrenie"]},
    {"label": "Psoriasis / psoriatic arthritis",
     "triggers": ["psoriasis", "psoriatic", "psoriatic arthritis", "plaque psoriasis"],
     "en": ["psoriasis", "psoriatic"], "de": ["psoriasis"],
     "fr": ["psoriasis", "psoriasique"]},
    {"label": "Atopic dermatitis", "triggers": ["atopic dermatitis", "eczema"],
     "en": ["atopic dermatitis", "eczema"],
     "de": ["atopische dermatitis", "neurodermitis", "ekzem"],
     "fr": ["dermatite atopique", "eczema"]},
    {"label": "Rheumatoid arthritis",
     "triggers": ["rheumatoid", "rheumatoid arthritis", "ra"],
     "en": ["rheumatoid"], "de": ["rheumatoide arthritis", "rheumatoider arthritis"],
     "fr": ["polyarthrite rhumatoide"]},
    {"label": "Axial spondyloarthritis",
     "triggers": ["ankylosing spondylitis", "axial spondyloarthritis", "axspa"],
     "en": ["ankylosing spondylitis", "spondyloarthritis", "axspa"],
     "de": ["spondylitis", "spondyloarthritis"], "fr": ["spondylarthrite", "spondyloarthrite"]},
    {"label": "Ulcerative colitis", "triggers": ["ulcerative colitis", "uc"],
     "en": ["ulcerative colitis"], "de": ["colitis ulcerosa"],
     "fr": ["rectocolite hemorragique", "rch"]},
    {"label": "Crohn's disease", "triggers": ["crohn", "crohn's", "crohn's disease"],
     "en": ["crohn"], "de": ["crohn"], "fr": ["crohn"]},
    {"label": "Inflammatory bowel disease", "triggers": ["ibd", "inflammatory bowel"],
     "en": ["inflammatory bowel", "ulcerative colitis", "crohn"],
     "de": ["colitis ulcerosa", "crohn"], "fr": ["rectocolite hemorragique", "crohn"]},
    {"label": "Asthma", "triggers": ["asthma"], "en": ["asthma"], "de": ["asthma"],
     "fr": ["asthme"]},
    {"label": "COPD", "triggers": ["copd"], "en": ["copd"],
     "de": ["copd", "chronisch obstruktive"],
     "fr": ["bpco", "bronchopneumopathie chronique", "broncho-pneumopathie chronique"]},
    {"label": "Idiopathic pulmonary fibrosis",
     "triggers": ["pulmonary fibrosis", "idiopathic pulmonary fibrosis", "ipf"],
     "en": ["pulmonary fibrosis"], "de": ["lungenfibrose"], "fr": ["fibrose pulmonaire"]},
    {"label": "Pulmonary hypertension",
     "triggers": ["pulmonary hypertension", "pulmonary arterial hypertension", "pah"],
     "en": ["pulmonary hypertension", "pulmonary arterial hypertension", "pah"],
     "de": ["pulmonale hypertonie", "pulmonalen hypertonie", "pulmonal arterielle hypertonie",
            "pulmonal arteriellen hypertonie"],
     "fr": ["hypertension arterielle pulmonaire", "hypertension pulmonaire", "htap"]},
    {"label": "Heart failure", "triggers": ["heart failure", "hf", "hfref", "hfpef"],
     "en": ["heart failure"], "de": ["herzinsuffizienz"], "fr": ["insuffisance cardiaque"]},
    {"label": "Hypercholesterolaemia",
     "triggers": ["hypercholesterolaemia", "hypercholesterolemia", "cholesterol",
                  "dyslipidaemia", "dyslipidemia", "ldl"],
     "en": ["hypercholesterolaemia", "hypercholesterolemia", "dyslipidaemia", "dyslipidemia"],
     "de": ["hypercholesterinamie", "dyslipidamie", "cholesterin"],
     "fr": ["hypercholesterolemie", "dyslipidemie", "cholesterol"]},
    {"label": "Hypertension",
     "triggers": ["hypertension", "high blood pressure", "arterial hypertension",
                  "essential hypertension"],
     # English puts the qualifier first ('pulmonary hypertension'); French, whose
     # 'hypertension' this also matches, puts it after ('hypertension oculaire').
     "en": [r"re:(?<!pulmonary arterial )(?<!pulmonary )(?<!ocular )(?<!portal )"
            r"(?<!intracranial )hypertension(?! arterielle pulmonaire)(?! pulmonaire)"
            r"(?! oculaire)(?! intraoculaire)(?! intra-oculaire)(?! portale)"
            r"(?! intracranienne)(?! arterielle pulmonaire)"],
     "de": [r"re:(?<!pulmonal )(?<!pulmonale )arterielle hypertonie",
            "essentielle hypertonie", "bluthochdruck"],
     "fr": [r"re:hypertension arterielle(?! pulmonaire)", "hta"]},
    {"label": "Thrombosis / anticoagulation",
     "triggers": ["thrombosis", "vte", "dvt", "pulmonary embolism", "anticoagulant",
                  "anticoagulation"],
     "en": ["thrombosis", "vte", "dvt", "pulmonary embolism", "anticoagula"],
     "de": ["thrombose", "embolie"], "fr": ["thrombose", "embolie", "mtev"]},
    {"label": "Atrial fibrillation / stroke", "triggers": ["atrial fibrillation", "af", "stroke"],
     "en": ["atrial fibrillation", "stroke"], "de": ["vorhofflimmern", "schlaganfall"],
     "fr": ["fibrillation atriale", "fibrillation auriculaire",
            "accident vasculaire cerebral", "avc"]},
    {"label": "Haemophilia", "triggers": ["haemophilia", "hemophilia"],
     "en": ["haemophilia", "hemophilia"], "de": ["hamophilie"], "fr": ["hemophilie"]},
    {"label": "Sickle cell / thalassaemia",
     "triggers": ["sickle cell", "sickle cell disease", "thalassaemia", "thalassemia"],
     "en": ["sickle cell", "thalassaemia", "thalassemia"],
     "de": ["sichelzell", "thalassamie"], "fr": ["drepanocytose", "thalassemie"]},
    {"label": "PNH", "triggers": ["pnh", "paroxysmal nocturnal"],
     "en": ["pnh", "paroxysmal nocturnal"], "de": ["hamoglobinurie", "pnh"],
     "fr": ["hemoglobinurie", "hpn"]},
    {"label": "Amyloidosis", "triggers": ["amyloidosis", "attr"], "en": ["amyloidosis", "attr"],
     "de": ["amyloidose"], "fr": ["amylose"]},
    {"label": "Macular degeneration / oedema", "triggers": ["macular", "amd", "dme"],
     "en": ["macular"], "de": ["makuladegeneration", "makulaodem", "makula"],
     "fr": ["degenerescence maculaire", "dmla", "oedeme maculaire", "maculaire"]},
    {"label": "Hereditary angioedema", "triggers": ["angioedema", "hae"],
     "en": ["angioedema"], "de": ["angioodem"], "fr": ["angioedeme", "angio-oedeme"]},
    {"label": "Lysosomal storage disorders",
     "triggers": ["fabry", "pompe", "gaucher", "mucopolysaccharidosis", "mps"],
     "en": ["fabry", "pompe", "gaucher", "mucopolysaccharidosis"],
     "de": ["fabry", "pompe", "gaucher", "mukopolysaccharidose", "mucopolysaccharidose"],
     "fr": ["fabry", "pompe", "gaucher", "mucopolysaccharidose"]},
    {"label": "Chronic kidney disease",
     "triggers": ["chronic kidney disease", "ckd", "kidney disease"],
     "en": ["chronic kidney disease", "ckd"],
     "de": ["chronische nierenerkrankung", "niereninsuffizienz"],
     "fr": ["maladie renale chronique", "insuffisance renale"]},
    {"label": "Osteoporosis", "triggers": ["osteoporosis"], "en": ["osteoporosis"],
     "de": ["osteoporose"], "fr": ["osteoporose"]},
    {"label": "Urticaria", "triggers": ["urticaria"], "en": ["urticaria"], "de": ["urtikaria"],
     "fr": ["urticaire"]},
    {"label": "Lupus", "triggers": ["lupus", "sle"], "en": ["lupus"], "de": ["lupus"],
     "fr": ["lupus"]},
    {"label": "Graft-versus-host disease",
     "triggers": ["graft-versus-host", "graft versus host", "gvhd"],
     "en": ["graft-versus-host", "graft versus host", "gvhd"],
     "de": ["graft-versus-host", "gvhd"],
     "fr": ["greffon contre l'hote", "maladie du greffon", "gvh"]},
    {"label": "Transplantation", "triggers": ["transplant", "transplantation"],
     "en": ["transplant"], "de": ["transplantation"], "fr": ["greffe", "transplantation"]},
    {"label": "Pain", "triggers": ["pain", "analgesic"], "en": ["pain", "analgesic"],
     "de": ["schmerz"], "fr": ["douleur", "antalgique"]},
    {"label": "Neurofibromatosis", "triggers": ["neurofibromatosis", "nf1"],
     "en": ["neurofibromatosis", "nf1"], "de": ["neurofibromatose"],
     "fr": ["neurofibromatose"]},
    {"label": "Glaucoma", "triggers": ["glaucoma"], "en": ["glaucoma"], "de": ["glaukom"],
     "fr": ["glaucome"]},
    {"label": "Insomnia / sleep", "triggers": ["insomnia", "sleep disorder", "narcolepsy"],
     "en": ["insomnia", "sleep disorder", "narcolepsy"],
     "de": ["schlafstorung", "insomnie", "narkolepsie"],
     "fr": ["insomnie", "troubles du sommeil", "narcolepsie"]},
    {"label": "Contraception", "triggers": ["contraception", "contraceptive"],
     "en": ["contracepti"], "de": ["kontrazeption", "verhutung"],
     "fr": ["contraception", "contraceptif"]},
    {"label": "Growth hormone deficiency", "triggers": ["growth hormone"],
     "en": ["growth hormone"], "de": ["wachstumshormon"], "fr": ["hormone de croissance"]},
]
# Qualifiers that narrow an English search but don't name a condition; they
# can't be matched against German or French text, so they only rank results.
# Plurals are caught by _is_stopword.
_QUERY_STOPWORDS = {
    "and", "or", "the", "for", "with", "without", "in", "of", "to", "a", "an", "adult", "adults",
    "patient", "patients", "treatment", "therapy", "advanced", "metastatic", "metastasis",
    "metastases", "locally", "unresectable", "relapsed", "refractory", "first", "second",
    "third", "line", "chronic", "acute", "severe", "moderate", "disease", "disorder",
    "syndrome", "cancer", "carcinoma", "tumour", "tumor", "positive", "negative", "mutation",
    "mutated", "type", "stage", "early", "previously", "untreated", "treated", "children",
    "child", "paediatric", "pediatric", "infection", "deficiency", "condition", "primary",
    "secondary", "maintenance", "adjuvant", "neoadjuvant", "combination", "monotherapy",
}


def _is_stopword(word):
    return (word in _QUERY_STOPWORDS
            or (word.endswith("s") and word[:-1] in _QUERY_STOPWORDS)
            or (word.endswith("es") and word[:-2] in _QUERY_STOPWORDS))


def _term_body(term):
    """A term that must start a word; very short ones (abbreviations) must also
    end it. 're:' terms are regular expressions, used as written."""
    if term.startswith("re:"):
        return term[3:]
    return re.escape(term) + (r"(?![a-z0-9])" if len(term) <= 4 else "")


def _term_pattern(term):
    return rf"(?<![a-z0-9]){_term_body(term)}"


def _any_term_regex(terms):
    """One pattern for all terms, with the shared word-start check hoisted out of
    the alternation — several times faster over 12k HAS records than repeating
    it per term."""
    if not terms:
        return None
    ordered = sorted(set(terms), key=len, reverse=True)
    return r"(?<![a-z0-9])(?:" + "|".join(_term_body(t) for t in ordered) + ")"


_ALL_ENTRY = next(e for e in CONDITION_TERMS if e["label"] == "Acute lymphoblastic leukaemia")


def expand_condition_query(agency, query):
    """
    ([term groups], [condition labels], [ranking words]) for a condition search.

    Each recognised condition is one group of terms (any one matches), and a
    record must match every group — 'HIV hepatitis' means both. Qualifiers and
    words the dictionary doesn't know only rank, since English words can't be
    expected in German or French text. When nothing is recognised, each
    distinctive word must match, cut to a stem so English Latin roots still
    meet their German and French cousins: 'myelodysplastic' → 'myelodyspla'
    finds 'myelodysplastische' and 'myélodysplasiques'. Abbreviations that are
    ambiguous in running text (UC, RA, MS, MM, …) are listed as triggers only,
    never as search terms.
    """
    raw = _text(query) or ""
    q = re.sub(r"\s+", " ", _fold(raw)).strip()
    if not q:
        return [], [], []
    lang = "de" if agency == "G-BA" else "fr"
    remaining = f" {q} "
    groups, labels = [], []

    def take(entry):
        if entry["label"] not in labels:
            labels.append(entry["label"])
            groups.append([t for t in dict.fromkeys(entry["en"] + entry[lang])])

    # 'ALL' in capitals is acute lymphoblastic leukaemia; 'all' is just a word.
    if re.search(r"(?<![A-Za-z])ALL(?![A-Za-z])", raw):
        take(_ALL_ENTRY)
        remaining = re.sub(r"(?<![a-z0-9])all(?![a-z0-9])", " ", remaining)
    triggers = sorted(((trigger, entry) for entry in CONDITION_TERMS
                       for trigger in entry["triggers"] + entry["en"] + entry["de"] + entry["fr"]
                       if not trigger.startswith("re:")),
                      key=lambda pair: -len(pair[0]))
    for trigger, entry in triggers:
        pattern = rf"(?<![a-z0-9]){re.escape(trigger)}(?![a-z0-9])"
        if re.search(pattern, remaining):
            remaining = re.sub(pattern, " ", remaining)
            take(entry)
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", remaining) if len(w) >= 2]
    distinct = [w if len(w) <= 5 else w[:max(6, len(w) - 4)] for w in words
                if not _is_stopword(w)]
    if groups:
        return groups, labels, distinct
    return [[w] for w in distinct], labels, []

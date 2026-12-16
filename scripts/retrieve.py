"""Retrieve recent obstetric anaesthesia literature via Europe PMC. Discovery only."""
import json, datetime, urllib.request, urllib.parse, time
from pathlib import Path
path=Path("evidence.json")
data=json.loads(path.read_text())
today=datetime.date.today()
start=today-datetime.timedelta(days=35)
base='((TITLE_ABS:obstetric OR TITLE_ABS:pregnan* OR TITLE_ABS:maternal OR TITLE_ABS:parturient OR TITLE_ABS:caesarean OR TITLE_ABS:cesarean OR TITLE_ABS:postpartum OR TITLE_ABS:intrapartum) AND (TITLE_ABS:anesthe* OR TITLE_ABS:anaesthe* OR TITLE_ABS:analgesi* OR TITLE_ABS:epidural OR TITLE_ABS:neuraxial OR TITLE_ABS:airway OR TITLE_ABS:resuscitation OR TITLE_ABS:hemorrhage OR TITLE_ABS:haemorrhage OR TITLE_ABS:simulation OR TITLE_ABS:"critical care" OR TITLE_ABS:"maternal safety" OR TITLE_ABS:vasopressor OR TITLE_ABS:collapse OR TITLE_ABS:sepsis OR TITLE_ABS:mortality)) OR ((TITLE_ABS:simulation OR TITLE_ABS:debriefing OR TITLE_ABS:"human factors") AND (TITLE_ABS:anaesthe* OR TITLE_ABS:anesthe* OR TITLE_ABS:obstetric OR TITLE_ABS:maternity))'
query=f'({base}) AND FIRST_PDATE:[{start} TO {today}]'
records=[]
cursor="*"
for page in range(10):
    params=urllib.parse.urlencode({"query":query,"format":"json","resultType":"core","pageSize":100,"cursorMark":cursor})
    with urllib.request.urlopen("https://www.ebi.ac.uk/europepmc/webservices/rest/search?"+params,timeout=60) as response:
        result=json.load(response)
    batch=result.get("resultList",{}).get("result",[])
    records.extend(batch)
    next_cursor=result.get("nextCursorMark")
    if not batch or not next_cursor or next_cursor==cursor: break
    cursor=next_cursor
    time.sleep(0.5)
else:
    raise RuntimeError("Search exceeds pagination cap; no partial update committed")
existing=data.get("articles",[])
seen={str(v).lower() for a in existing for v in (a["id"], a.get("doi"), "PMID "+str(a["pmid"]) if a.get("pmid") else None) if v}
for r in records:
    doi=r.get("doi")
    pmid=r.get("pmid")
    if not doi and not pmid: continue
    key=doi or "PMID "+pmid
    if key.lower() in seen or (pmid and "pmid "+pmid in seen): continue
    title=r.get("title","").strip()
    if not title: continue
    t=title.lower()
    rules=[
        ("Simulation",("simulation","debrief","faculty","human factors","training")),
        ("Guidelines",("guideline","consensus","recommendation")),
        ("Haemorrhage",("haemorrhage","hemorrhage","transfusion","blood loss")),
        ("Airway",("airway","intubation","aspiration")),
        ("Haemodynamics",("hypotension","vasopressor","phenylephrine","norepinephrine","noradrenaline")),
        ("Complications",("dural puncture","headache","high spinal","neurolog","toxicity","failed block")),
        ("High-risk obstetrics",("preeclampsia","pre-eclampsia","eclampsia","accreta","obesity","cardiac")),
        ("Critical care",("critical care","resuscitation","collapse","sepsis","intensive care","embolism")),
        ("Maternal safety",("mortality","morbidity","inequality","disparity","safety")),
        ("Postpartum care",("postpartum","postoperative","breastfeeding","recovery")),
        ("Labour analgesia",("labour","labor","remifentanil","epidural")),
        ("Caesarean anaesthesia",("caesarean","cesarean","spinal anaesth","spinal anesth")),
    ]
    cat=next((category for category,terms in rules if any(x in t for x in terms)),"Research")
    existing.append({"id":key,"doi":doi,"pmid":pmid,"publication_types":r.get("pubTypeList",{}).get("pubType",[]),"source":"Europe PMC","title":title,"date":r.get("firstPublicationDate") or r.get("pubYear") or "Unknown","journal":r.get("journalTitle") or r.get("journalInfo",{}).get("journal",{}).get("title") or "Source metadata pending","category":cat,"status":"Automatically discovered · relevance and appraisal pending","summary":"Newly indexed candidate publication. Open the original source to assess relevance and findings.","critique":"Not yet appraised. Automated topic classification is provisional; no clinical recommendation is made.","url":"https://doi.org/"+doi if doi else "https://pubmed.ncbi.nlm.nih.gov/"+pmid+"/"})
    seen.add(key.lower())
    if pmid: seen.add("pmid "+pmid)
data.update(updated=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),articles=existing)
path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
print(f"Retrieved {len(records)} candidates; total records {len(existing)}")

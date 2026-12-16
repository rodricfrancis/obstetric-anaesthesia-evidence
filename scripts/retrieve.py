"""Retrieve recent obstetric anaesthesia literature via Europe PMC. Discovery only."""
import json, datetime, urllib.request, urllib.parse, urllib.error, time, re, xml.etree.ElementTree as ET
from pathlib import Path
path=Path("evidence.json")
data=json.loads(path.read_text())
today=datetime.date.today()
backfill=not data.get('backfill_completed')
start=today-datetime.timedelta(days=365 if backfill else 35)
base='((TITLE_ABS:obstetric OR TITLE_ABS:pregnan* OR TITLE_ABS:maternal OR TITLE_ABS:parturient OR TITLE_ABS:caesarean OR TITLE_ABS:cesarean OR TITLE_ABS:postpartum OR TITLE_ABS:intrapartum) AND (TITLE_ABS:anesthe* OR TITLE_ABS:anaesthe* OR TITLE_ABS:analgesi* OR TITLE_ABS:epidural OR TITLE_ABS:neuraxial OR TITLE_ABS:airway OR TITLE_ABS:resuscitation OR TITLE_ABS:hemorrhage OR TITLE_ABS:haemorrhage OR TITLE_ABS:simulation OR TITLE_ABS:"critical care" OR TITLE_ABS:"maternal safety" OR TITLE_ABS:vasopressor OR TITLE_ABS:collapse OR TITLE_ABS:sepsis OR TITLE_ABS:mortality)) OR ((TITLE_ABS:simulation OR TITLE_ABS:debriefing OR TITLE_ABS:"human factors") AND (TITLE_ABS:anaesthe* OR TITLE_ABS:anesthe* OR TITLE_ABS:obstetric OR TITLE_ABS:maternity))'
simulation='((TITLE_ABS:simulation OR TITLE_ABS:debriefing OR TITLE_ABS:"human factors" OR TITLE_ABS:"team training" OR TITLE_ABS:"simulation-based education") AND (TITLE_ABS:obstetric OR TITLE_ABS:maternity OR TITLE_ABS:midwifery OR TITLE_ABS:maternal OR TITLE_ABS:anaesthe* OR TITLE_ABS:anesthe*))'
landmark='(PUB_TYPE:"randomized controlled trial" OR PUB_TYPE:"systematic review" OR PUB_TYPE:"meta-analysis" OR PUB_TYPE:"practice guideline" OR PUB_TYPE:"guideline")'
def europe_search(query):
    cursor="*"
    for page in range(100):
        params=urllib.parse.urlencode({"query":query,"format":"json","resultType":"core","pageSize":100,"cursorMark":cursor})
        for attempt in range(4):
            try:
                with urllib.request.urlopen("https://www.ebi.ac.uk/europepmc/webservices/rest/search?"+params,timeout=60) as response:
                    result=json.load(response)
                break
            except (OSError, ValueError):
                if attempt==3: raise
                time.sleep(5*2**attempt)
        batch=result.get("resultList",{}).get("result",[])
        yield from batch
        next_cursor=result.get("nextCursorMark")
        if not batch or not next_cursor or next_cursor==cursor: return
        cursor=next_cursor
        time.sleep(0.25)
    raise RuntimeError("Pagination cap exceeded; refusing incomplete update")
def ncbi_request(endpoint, params, post=False):
    url="https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"+endpoint
    encoded=urllib.parse.urlencode(params)
    for attempt in range(5):
        try:
            req=urllib.request.Request(url if post else url+"?"+encoded, data=encoded.encode() if post else None, headers={"User-Agent":"ObstetricEvidence/1.0"})
            with urllib.request.urlopen(req,timeout=60) as response:
                payload=response.read()
            time.sleep(0.4)
            return payload
        except OSError:
            if attempt==4: raise
            time.sleep(5*2**attempt)

def pubmed_search(query):
    # Translate the limited Europe PMC query grammar used by this script.
    query=re.sub(r'FIRST_PDATE:\[([0-9-]+) TO ([0-9-]+)\]',lambda m:'"'+m[1].replace("-","/")+'"[Date - Publication] : "'+m[2].replace("-","/")+'"[Date - Publication]',query)
    query=query.replace(" AND SRC:MED","")
    query=re.sub(r'TITLE_ABS:("[^"]+"|[\w*]+)',r'\1[Title/Abstract]',query)
    query=re.sub(r'PUB_TYPE:("[^"]+")',r'\1[Publication Type]',query)
    search_result=json.loads(ncbi_request("esearch.fcgi",{"db":"pubmed","term":query,"retmode":"json","retmax":10000}))["esearchresult"]
    ids=search_result.get("idlist",[])
    if int(search_result["count"])>len(ids): raise RuntimeError("PubMed result cap exceeded")
    for i in range(0,len(ids),100):
        root=ET.fromstring(ncbi_request("efetch.fcgi",{"db":"pubmed","id":",".join(ids[i:i+100]),"retmode":"xml"},True))
        for article in root.findall("PubmedArticle"):
            med=article.find("MedlineCitation")
            a=med.find("Article")
            if a is None: continue
            title=a.find("ArticleTitle")
            doi=next((x.text for x in article.findall("./PubmedData/ArticleIdList/ArticleId") if x.get("IdType")=="doi"),None)
            date=a.find("ArticleDate")
            if date is None: date=a.find("./Journal/JournalIssue/PubDate")
            year=date.findtext("Year") if date is not None else None
            month=date.findtext("Month") if date is not None else None
            day=date.findtext("Day") if date is not None else None
            if month and not month.isdigit():
                try: month=str(datetime.datetime.strptime(month[:3],"%b").month)
                except ValueError: month=None
            published=year or "Unknown"
            if year and month: published=year+"-"+month.zfill(2)+("-"+day.zfill(2) if day else "")
            yield {"pmid":med.findtext("PMID"),"doi":doi,"title":"".join(title.itertext()) if title is not None else "","journalTitle":a.findtext("./Journal/Title"),"firstPublicationDate":published,"pubTypeList":{"pubType":[x.text for x in a.findall("./PublicationTypeList/PublicationType")]},"retrievalSource":"PubMed"}
def search(query):
    global use_pubmed
    if not use_pubmed:
        try:
            batch=list(europe_search(query))
            yield from batch
            return
        except (OSError, ValueError) as exc:
            print("Europe PMC failed; switching to PubMed:",exc,flush=True)
            use_pubmed=True
    yield from pubmed_search(query)

use_pubmed=False
records=[]
# Use bounded date intervals for the initial search; keep a rolling overlap thereafter.
for scope,expression in (("Clinical",base),("Simulation",simulation)):
    day=start
    while day<=today:
        end=min(day+datetime.timedelta(days=30),today)
        query=f'({expression}) AND SRC:MED AND FIRST_PDATE:[{day} TO {end}]'
        records.extend((scope,r) for r in search(query))
        day=end+datetime.timedelta(days=1)
if backfill:
    day=today-datetime.timedelta(days=365*5+1)
    while day<start:
        end=min(day+datetime.timedelta(days=89),start-datetime.timedelta(days=1))
        query=f'(({base}) OR ({simulation})) AND {landmark} AND SRC:MED AND FIRST_PDATE:[{day} TO {end}]'
        records.extend(("Landmark candidate",r) for r in search(query))
        day=end+datetime.timedelta(days=1)
existing=data.get("articles",[])
seen={str(v).lower() for a in existing for v in (a["id"], a.get("doi"), "PMID "+str(a["pmid"]) if a.get("pmid") else None) if v}
for scope,r in records:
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
    cat="Simulation" if scope=="Simulation" else next((category for category,terms in rules if any(x in t for x in terms)),"Research")
    existing.append({"collection":scope,"id":key,"doi":doi,"pmid":pmid,"publication_types":r.get("pubTypeList",{}).get("pubType",[]),"source":r.get("retrievalSource","Europe PMC"),"title":title,"date":r.get("firstPublicationDate") or r.get("pubYear") or "Unknown","journal":r.get("journalTitle") or r.get("journalInfo",{}).get("journal",{}).get("title") or "Source metadata pending","category":cat,"status":"Automatically discovered · relevance and appraisal pending","summary":"Newly indexed candidate publication. Open the original source to assess relevance and findings.","critique":"Not yet appraised. Automated topic classification is provisional; no clinical recommendation is made.","url":"https://doi.org/"+doi if doi else "https://pubmed.ncbi.nlm.nih.gov/"+pmid+"/"})
    seen.add(key.lower())
    if pmid: seen.add("pmid "+pmid)
data.update(backfill_completed=True,updated=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),articles=existing)
path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
print(f"Retrieved {len(records)} candidates; total records {len(existing)}")

from app.phase3_structured import html_rows, json_records, xml_records
import asyncio
import io
import json
import re
import logging

log = logging.getLogger(__name__)

try:
    import feedparser
except ImportError:
    feedparser = None
try:
    import trafilatura
except ImportError:
    trafilatura = None
from bs4 import BeautifulSoup, FeatureNotFound
from defusedxml import ElementTree
import csv
import zipfile
from openpyxl import load_workbook
from pypdf import PdfReader
from app.phase3_extensions import ocr_pages, pdf_tables

from urllib.parse import urljoin, urlsplit
from app.detector import detect_source_type
from app.fetcher import fetch_raw

from app.content_quality import assess_content

MIN_CHARS = 500


def _section(heading, text, pages=None):
    return {"heading": heading, "text": text, "page_numbers": pages or []}


def _result(content_type, method, text, sections, title=None, author=None,
            published_date=None, status="success", error_type=None, **extra):
    return {
        "content_type": content_type, "method": method, "text": text, "sections": sections,
        "title": title, "author": author, "published_date": published_date,
        "status": status, "error_type": error_type, **extra,
    }


def _failed(content_type, method, error_type, **extra):
    return _result(content_type, method, "", [], status="failed", error_type=error_type, **extra)


def _sections_from_markdown(md: str):
    sections, heading, buf = [], None, []

    def flush():
        txt = "\n".join(buf).strip()
        if txt:
            sections.append(_section(heading, txt))

    for line in md.splitlines():
        m = re.match(r"^#{1,6}\s+(.*)", line)
        if m:
            flush()
            heading, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    flush()
    return sections


# ---------------- HTML ----------------
def discover_resources(root, url, limit=60):
    """References only: no external fetch, execution or visual interpretation."""
    found=[]; seen=set()
    for tag in root.select('img, a[href], iframe[src]'):
        raw=tag.get('src') if tag.name!='a' else tag.get('href')
        if not raw or raw.startswith('#'):continue
        try:
            target=urljoin(url,raw); parsed=urlsplit(target)
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or len(target)>2048:continue
        except ValueError:continue
        label=(tag.get('alt') or tag.get('title') or tag.get_text(' ',strip=True))[:300]
        if tag.name=='img':
            if not label or re.search(r'\b(logo|icon|avatar|advertisement)\b',label,re.I):continue
            kind='image'
        elif re.search(r'\.(csv|xlsx|xls|geojson|kml|json|zip)(?:$)',parsed.path,re.I):kind='dataset'
        elif parsed.path.lower().endswith('.pdf'):kind='pdf'
        elif re.search(r'\b(map|gis|geojson)\b',label+' '+parsed.path,re.I):kind='map'
        elif tag.name=='iframe':kind='embedded'
        else:kind='link'
        if target in seen:continue
        seen.add(target);found.append({'url':target,'kind':kind,'label':label,'parent_url':url,'status':'discovered_not_acquired'})
        if len(found)>=limit:break
    return found

def _process_html_internal(body: bytes, url: str):
    try:
        soup = BeautifulSoup(body, "lxml")
    except (FeatureNotFound, ImportError, OSError) as exc:
        log.warning("Native HTML parser unavailable; using html.parser: %s", exc)
        soup = BeautifulSoup(body, "html.parser")
    def meta(*names):
        for name in names:
            tag=soup.find("meta",attrs={"property":name}) or soup.find("meta",attrs={"name":name})
            if tag and tag.get("content"): return str(tag["content"]).strip()
        return None
    title=meta("og:title") or (soup.title.get_text(strip=True) if soup.title else None)
    if title and re.search(r"^(just a moment|access denied|verify (you|your)|captcha|sign in|log in|subscribe to continue)",title,re.I):
        return _result("webpage","beautifulsoup","",[],title,status="restricted",error_type="access_interstitial",needs_browser=False)
    author=meta("author","article:author")
    if author and ("authority control" in author.lower() or len(author)>250 or author.startswith(("http://","https://"))): author=None
    date=meta("article:published_time","datePublished","citation_publication_date")
    modified=meta("article:modified_time","dateModified")
    structured=[]
    # Only parse bounded, explicitly typed JSON-LD. Never execute scripts.
    for script in soup.select('script[type="application/ld+json"]')[:20]:
        raw=script.string or ''
        if not raw or len(raw)>100000:continue
        try: data=json.loads(raw)
        except (ValueError,RecursionError):continue
        nodes=data if isinstance(data,list) else [data]
        if isinstance(data,dict) and isinstance(data.get('@graph'),list):nodes=data['@graph']
        for node in nodes[:50]:
            if not isinstance(node,dict):continue
            kinds=node.get('@type',[]);kinds=[kinds] if isinstance(kinds,str) else kinds
            if not isinstance(kinds,list) or not any(k in ('Dataset','Observation','StatisticalVariable','RealEstateListing','Product','Offer') for k in kinds):continue
            fields={k:v for k,v in node.items() if k in ('@type','name','description','datePublished','dateModified','temporalCoverage','spatialCoverage','variableMeasured','measurementTechnique','value','unitText','price','priceCurrency','offers','observation','distribution')}
            txt=json.dumps(fields,ensure_ascii=False,indent=2)
            if len(txt)<=12000:structured.append(_section('Published structured data',txt))
    root=soup.select_one("article, main, #mw-content-text") or soup.body or soup
    for tag in root.select("script,style,nav,footer,header,aside,noscript,[hidden],[aria-hidden=true],.navbox,.mw-editsection,.reflist,sup.reference, .reference, [role=navigation]"):
        tag.decompose()
    for tag in root.select("math"):
        alt=tag.get("alttext") or tag.get_text(" ",strip=True)
        tag.replace_with(alt or "[formula unavailable]")
    sections=[]; heading=None; buf=[]; skip_level=None; table_warnings=[]
    def flush():
        if buf: sections.append(_section(heading,"\n".join(buf)));buf.clear()
    for tag in root.find_all(["h1","h2","h3","h4","h5","h6","p","li","table","pre","dl","dt","dd","div"]):
        # Skip nested atomic blocks, not layout containers. Otherwise a wrapping
        # div flattens headings, tables and paragraphs into a single line.
        if tag.find_parent(["p","li","table","pre","dl","dt","dd"]): continue
        if tag.name=="div" and tag.find(["h1","h2","h3","h4","h5","h6","p","li","table","pre","dl","dt","dd","div"]):
            direct=" ".join(str(x).strip() for x in tag.find_all(string=True,recursive=False) if str(x).strip())
            if direct and skip_level is None:buf.append(direct)
            continue
        if tag.name.startswith("h") and tag.name[1:].isdigit():
            flush(); level=int(tag.name[1]); heading=tag.get_text(" ",strip=True)
            if skip_level is not None and level<=skip_level:skip_level=None
            if re.fullmatch(r"references|bibliography|further reading|external links|see also|sources|citations",heading,re.I):skip_level=level
        elif skip_level is None:
            if tag.name=="dl":
                flush()
                items=tag.find_all(["dt","dd"], recursive=False)
                if not items or items[0].name!="dt" or len(items)!=len(tag.find_all(["dt","dd"])):
                    buf.append(tag.get_text(" ",strip=True))
                    continue
                label=None
                for item in items:
                    if item.name=="dt":
                        label=item.get_text(" ",strip=True)
                    elif label:
                        value=item.get_text(" ",strip=True)
                        if value:
                            sections.append(_section(heading or "Definition list", label+": "+value))
                continue
            if tag.name=="table":
                try:
                    advanced=html_rows(tag)
                except ValueError:
                    advanced=[]; table_warnings.append("ambiguous_html_table")
                if advanced:
                    flush()
                    sections.extend(_section(heading or "HTML table", row) for row in advanced)
                    continue
                rows=[]; headers=None
                for row in tag.find_all("tr"):
                    if row.find_parent("table") is not tag:continue
                    cells=row.find_all(["td","th"],recursive=False)
                    values=[c.get_text(" ",strip=True) for c in cells]
                    if not values:continue
                    simple=all(c.get("colspan","1")=="1" and c.get("rowspan","1")=="1" for c in cells)
                    if all(c.name=="th" for c in cells):
                        headers=values if simple else None
                        rows.append(" | ".join(values))
                    elif simple and headers and len(headers)==len(values):
                        rows.append(" | ".join(f"{h}: {v}" for h,v in zip(headers,values)))
                    else:
                        rows.append(" | ".join(values))
                        if not simple:headers=None
                caption=tag.find("caption",recursive=False)
                txt="\n".join(([caption.get_text(" ",strip=True)] if caption else [])+rows)
            else: txt=tag.get_text(" ",strip=True)
            if txt:buf.append(txt)
    flush()
    # Trafilatura is used as an independent fallback for non-semantic page layouts.
    used_trafilatura = False
    original_text = "\n\n".join(
        s["text"] for s in sections
    )
    original_quality = assess_content(original_text)

    if (
        original_quality["classification"] != "substantial"
        and trafilatura is not None
        and not root.find("table")
    ):
        try:
            fallback_root = BeautifulSoup(str(root), "html.parser")

            excluded = re.compile(
                r"references|bibliography|further reading|external links|see also|sources|citations",
                re.I
            )

            headings = list(fallback_root.find_all(
                ["h1", "h2", "h3", "h4", "h5", "h6"]
            ))

            for heading in headings:
                if not heading.name:
                    continue
                if not excluded.fullmatch(
                    heading.get_text(" ", strip=True)
                ):
                    continue

                level = int(heading.name[1])
                sibling = heading.next_sibling

                while sibling is not None:
                    following = sibling.next_sibling
                    name = getattr(sibling, "name", None)

                    if (
                        name in ("h1", "h2", "h3", "h4", "h5", "h6")
                        and int(name[1]) <= level
                    ):
                        break

                    sibling.extract()
                    sibling = following

                heading.decompose()

            md = trafilatura.extract(
                str(fallback_root),
                url=url,
                include_tables=True,
                include_comments=False,
                output_format="markdown"
            ) or ""

            candidate = _sections_from_markdown(md)

            # Preserve methodology notes but exclude reference-only sections.
            candidate = [
                section for section in candidate
                if not re.fullmatch(
                    r"references|bibliography|further reading|external links|see also|sources|citations",
                    (section.get("heading") or "").strip(),
                    re.I
                )
            ]

            candidate_text = "\n\n".join(
                s["text"] for s in candidate
            )

            candidate_quality = assess_content(candidate_text)

            original_normalized = " ".join(original_text.split())
            candidate_normalized = " ".join(candidate_text.split())

            preserves_original = (
                not original_normalized
                or original_normalized in candidate_normalized
            )

            if (
                candidate
                and preserves_original
                and candidate_quality["classification"] != "inadequate"
                and candidate_quality["score"] > original_quality["score"]
            ):
                sections = candidate
                used_trafilatura = True

        except Exception:
            # Keep the original extraction if fallback fails.
            pass
    sections.extend(structured)
    if sections:sections[0]["resources"]=discover_resources(root,url)
    text="\n\n".join(x["text"] for x in sections)
    if not text:return _failed("webpage","beautifulsoup+trafilatura","insufficient_content",needs_browser=True)
    quality = assess_content(text)

    if quality["classification"] == "inadequate":
        return _failed(
            "webpage",
            "beautifulsoup+trafilatura",
            "inadequate_content",
            needs_browser=not quality["possible_access_challenge"],
            quality=quality
        )

    method="trafilatura" if used_trafilatura else "beautifulsoup"
    return _result("webpage",method,text,sections,title,author,date,status="success" if len(text)>=MIN_CHARS and not table_warnings else "partial_success",error_type=";".join(table_warnings) or (None if len(text)>=MIN_CHARS else "thin_content"),needs_browser=(
        len(text)<MIN_CHARS
        or quality["classification"] != "substantial"
    ),modified_date=modified,quality=quality)


# ---------------- PDF ----------------
def process_pdf(body: bytes):
    try:
        reader = PdfReader(io.BytesIO(body))
        if reader.is_encrypted:
            reader.decrypt("")
        if len(reader.pages)>500:return _failed("pdf","pypdf","page_limit")
        pages = list(reader.pages)
    except Exception:
        return _failed("pdf", "pypdf", "invalid_or_encrypted_pdf")

    sections, parts = [], []
    missing_pages = []
    for i, page in enumerate(pages, start=1):
        try:
            t = (page.extract_text() or "").strip()
        except Exception:
            t = ""
        if t:
            sections.append(_section(f"Page {i}", t, [i]))
            parts.append(t)
        else:
            missing_pages.append(i)
    recovered = ocr_pages(body, missing_pages)
    for n,t in recovered.items():
        sections.append(_section(f"Page {n} (OCR, unverified)", t, [n]))
    missing_pages = [n for n in missing_pages if n not in recovered]
    sections.sort(key=lambda s:s['page_numbers'][0])
    text = "\n\n".join(s['text'] for s in sections)
    tables, table_warnings = pdf_tables(body, len(pages)) if text else ([], [])
    sections.extend(tables)
    text = "\n\n".join(s['text'] for s in sections)

    title = author = None
    try:
        if reader.metadata:
            title, author = reader.metadata.title, reader.metadata.author
    except Exception:
        pass

    ocr_required = bool(missing_pages) or len(text) < 10 * max(1, len(pages))
    if ocr_required and not text:
        return _failed("pdf", "pypdf", "ocr_required", page_count=len(pages), ocr_required=True)
    return _result("pdf", "pypdf" + ("+tesseract" if recovered else "") + ("+pdfium_tables" if tables else ""), text, sections, title, author,
                   page_count=len(pages), ocr_required=ocr_required, missing_pages=missing_pages,
                   status="partial_success" if ocr_required or recovered or table_warnings else "success",
                   error_type="ocr_required" if ocr_required else "ocr_unverified" if recovered else ";".join(table_warnings) or None,
                   ocr_pages=list(recovered), table_warnings=table_warnings)


# ---------------- RSS / Atom ----------------
def process_feed(body: bytes):
    if feedparser is None:
        return process_xml(body)
    feed = feedparser.parse(body)
    if not feed.entries:
        return _failed("feed", "feedparser", "no_entries")
    sections, parts, links = [], [], []
    for e in feed.entries:
        summary = re.sub(r"<[^>]+>", " ", e.get("summary", "") or "").strip()
        date = e.get("published", "") or e.get("updated", "")
        link = e.get("link", "")
        txt = f"{summary}\nPublished: {date}\nLink: {link}".strip()
        sections.append(_section(e.get("title"), txt))
        parts.append(f"{e.get('title', '')}\n{txt}")
        if link:
            links.append(link)
    return _result("feed", "feedparser", "\n\n".join(parts), sections,
                   feed.feed.get("title"), None, feed.feed.get("updated"),
                   entry_count=len(feed.entries), entry_links=links[:50])


# ---------------- JSON / API ----------------
def process_json(body: bytes):
    try:
        data = json.loads(body)
    except Exception:
        return _failed("api", "json", "invalid_json")
    text = json.dumps(data, indent=2, ensure_ascii=False)
    title = data.get("title") if isinstance(data, dict) else None
    if not title and isinstance(data, dict):
        for v in data.values():
            if isinstance(v, dict) and v.get("title"):
                title = v["title"]
                break
    try:
        sections=json_records(data)
    except (ValueError, RecursionError):
        return _failed("api","json","structure_limit")
    return _result("api", "json", "\n\n".join(s["text"] for s in sections), sections, title)


# ---------------- plain text ----------------
def process_text(body: bytes):
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        return _failed("text", "plain_text", "empty_content")
    return _result("text", "plain_text", text, [_section(None, text)])


# PHASE3_V10_TABLE_CONTEXT
def process_csv(body):
    try:
        if body.startswith((b"\xff\xfe", b"\xfe\xff")):
            decoded = body.decode("utf-16")
        else:
            decoded = body.decode("utf-8-sig")
        try:
            dialect = csv.Sniffer().sniff(decoded[:8192], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(io.StringIO(decoded, newline=""), dialect, strict=True)
        header = next(reader, None)
        if not header: return _failed("api", "csv", "empty_content")
        if len(header)>200: return _failed("api", "csv", "column_limit")
        sections=[]; warnings=[]; total=0
        for i,row in enumerate(reader,2):
            if i>10001:
                warnings.append("csv_row_limit"); break
            if not row: continue
            # Do not guess header relationships for ragged or ambiguous rows.
            if len(row)==len(header) and all(h.strip() for h in header) and len(set(header))==len(header):
                text=" | ".join(f"{h}: {v}" for h,v in zip(header,row))
            else:
                text="Header: "+" | ".join(header)+"\nRow: "+" | ".join(row)
                warnings.append("csv_ambiguous_row")
            total+=len(text)
            if total>2000000:
                warnings.append("csv_text_limit"); break
            sections.append(_section(f"CSV record {i}",text))
        if not sections: sections=[_section("Header"," | ".join(header))]
        return _result("api","csv","\n".join(x["text"] for x in sections),sections,status="partial_success" if warnings else "success",error_type=";".join(sorted(set(warnings))) or None)
    except Exception:return _failed("api","csv","invalid_csv")


def process_xml(body):
    try:
        root=ElementTree.fromstring(body)
        text=ElementTree.tostring(root,encoding="unicode")
        sections=xml_records(root)
        return _result("api","defusedxml","\n\n".join(s["text"] for s in sections),sections)
    except Exception:return _failed("api","defusedxml","invalid_or_unsafe_xml")

def process_excel(body):
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            if sum(x.file_size for x in z.infolist()) > 100*1024*1024:
                return _failed("api", "openpyxl", "expanded_size_limit")
        wb = load_workbook(io.BytesIO(body), read_only=True, data_only=True, keep_links=False)
        sections, warnings = [], set()
        total = 0
        try:
            for ws in wb:
                if (ws.max_row or 0)>10000 or (ws.max_column or 0)>200:
                    return _failed("api", "openpyxl", "worksheet_limit")
                header = None
                for i, row in enumerate(ws.iter_rows(values_only=True), 1):
                    if i>10000 or len(row)>200:
                        return _failed("api", "openpyxl", "worksheet_limit")
                    if all(v is None for v in row):
                        continue
                    values = ["" if v is None else str(v) for v in row]
                    if header is None:
                        header = values
                        valid = all(isinstance(v,str) and v.strip() for v in row) and len({v.strip().casefold() for v in values})==len(values)
                        text = " | ".join(values)
                        if not valid: warnings.add("excel_ambiguous_header")
                    elif valid and len(values)==len(header):
                        text = " | ".join(f"{h}: {v}" for h,v in zip(header,values))
                    else:
                        text = "First row: " + " | ".join(header) + "\nRow: " + " | ".join(values)
                        warnings.add("excel_ambiguous_row")
                    total += len(text)
                    if total>2000000 or len(sections)>=10000:
                        return _failed("api", "openpyxl", "excel_output_limit")
                    sections.append(_section(f"{ws.title}: row {i}", text))
        finally:
            wb.close()
        if not sections: return _failed("api", "openpyxl", "empty_content")
        return _result("api", "openpyxl", "\n".join(x["text"] for x in sections), sections,
                       status="partial_success" if warnings else "success", error_type=";".join(sorted(warnings)) or None)
    except Exception:
        return _failed("api", "openpyxl", "invalid_excel")


# ---------------- router ----------------
def process_image(body):
    try:
        from app.image_ocr import extract_image_text
    except ImportError:
        return _failed(
            "text", "tesseract_ocr",
            "ocr_dependency_unavailable"
        )

    result = extract_image_text(body)

    if result["status"] != "partial_success":
        return _failed(
            "text",
            "tesseract_ocr",
            result.get("error_type", "ocr_failed")
        )

    text = result["text"]

    return _result(
        "text",
        "tesseract_ocr",
        text,
        [_section("Unverified image OCR", text)],
        status="partial_success",
        error_type="ocr_unverified",
        image_ocr=result,
        needs_browser=False
    )


def route_and_extract(source_type: str, body: bytes, url: str):
    if source_type == "image":
        return process_image(body)
    if source_type == "html":
        return process_html(body, url)
    if source_type == "pdf":
        return process_pdf(body)
    if source_type == "rss":
        return process_feed(body)
    if source_type == "json":
        return process_json(body)
    if source_type == "csv": return process_csv(body)
    if source_type == "xml": return process_xml(body)
    if source_type == "excel": return process_excel(body)
    if source_type == "text":
        return process_text(body)
    return _result("text", "none", "", [], status="unsupported", error_type=f"unsupported_{source_type}")


async def acquire_source(source, task):
    raw = await fetch_raw(source.url)
    if raw.status != "success":
        return {"status": raw.status, "error_type": raw.error_type, "raw": raw,
                "retryable": raw.retryable, "retry_attempts": raw.retry_attempts}

    final_url = raw.final_url or source.url
    det = detect_source_type(raw.body, raw.content_type, final_url)
    ext = await asyncio.to_thread(route_and_extract, det["detected_source_type"], raw.body, final_url)
    return {"status": ext["status"], "error_type": ext.get("error_type"), "raw": raw,
            "detection": det, "extraction": ext, "retry_attempts": raw.retry_attempts}

def process_html(body: bytes, url: str):
    from app.content_completeness import assess_completeness

    result = _process_html_internal(body, url)

    if result.get("status") in ("success", "partial_success"):
        from app.pagination import discover_pagination

        pagination = discover_pagination(body, url)
        sections = result.get("sections", [])

        if sections and pagination:
            existing = sections[0].get("resources", [])
            page_urls = {r["url"] for r in pagination}

            sections[0]["resources"] = pagination + [
                r for r in existing
                if r.get("url") not in page_urls
            ]


    if result.get("status") != "restricted":
        from app.embedded_data import extract_embedded_data
        result["embedded_data"] = extract_embedded_data(body)

        from app.chart_data import extract_chart_data

        result["chart_data"] = extract_chart_data(
            result["embedded_data"]
        )

        from app.svg_data import extract_svg_data

        result["svg_data"] = extract_svg_data(body)

    if result.get("status") != "restricted":
        result["completeness"] = assess_completeness(
            body,
            result
        )

    return result

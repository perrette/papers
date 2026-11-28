"""Metadata of a PDF: its text, the DOIs it contains, and the bibtex of the
paper, checked against the text (the queries themselves are in
papers.fetch)."""
import os
import shutil
import re
import tempfile

import logging

from papers.ascii import to_ascii

from papers import logger
from papers.encoding import family_names
from papers.entries import get_entry_val, parse_string
from papers.fetch import (DOIRequestError, RequestFailed, fetch_bibtex_by_doi, fetch_bibtex_by_fulltext_crossref,
                          fetch_bibtex_by_fulltext_scholar)
from papers.openalex import fetch_bibtex_by_fulltext_openalex


class DOIParsingError(ValueError):
    pass


# PDF reading
# ===========
def readpdf_pymupdf(pdf_path, pages=None, first=None, last=None):
    import pymupdf

    # Open the PDF file
    document = pymupdf.open(pdf_path)
    text = ""

    # Iterate through the pages
    for page_num in range(len(document)):
        if pages is not None and page_num+1 not in pages:
            continue
        elif first is not None and page_num+1 < first:
            continue
        elif last is not None and page_num+1 > last:
            continue
        page = document.load_page(page_num)
        text += page.get_text()

    return text

def readpdf_poputils(pdf, first=None, last=None, pages=None):
    "text of a PDF with pdftotext (poppler-utils), when PyMuPDF is not installed"
    import subprocess as sp
    with tempfile.TemporaryDirectory() as tmpdir:
        tmptxt = os.path.join(tmpdir, 'pdf.txt')
        cmd = ['pdftotext']
        if first is not None: cmd.extend(['-f', str(first)])
        if last is not None: cmd.extend(['-l', str(last)])
        cmd.extend([pdf, tmptxt])
        logger.debug(' '.join(cmd))
        sp.check_call(cmd)
        return open(tmptxt).read()

def _unreadable(text):
    """whether a text is mostly control characters: what PyMuPDF reads in
    some older PDFs whose fonts have no Unicode map (glyph numbers \\x01,
    \\x02...), which pdftotext reads"""
    chars = [c for c in text if not c.isspace()]
    control = sum(1 for c in chars if ord(c) < 32)
    return bool(chars) and control > 0.2 * len(chars)


def readpdf(pdf, first=None, last=None):
    # TODO the python package pdftotext can do this directly, with no temp file and no I/O.
    if not os.path.isfile(pdf):
        raise ValueError(repr(pdf) + ": not a file")
    try:
        text = readpdf_pymupdf(pdf, first=first, last=last)
    except ImportError:
        logger.warning("PyMuPDF not installed, using pdftotext")
        return readpdf_poputils(pdf, first=first, last=last)
    if _unreadable(text) and shutil.which('pdftotext'):
        logger.info(f'{pdf}: the text read by PyMuPDF is unreadable, read with pdftotext')
        try:
            return readpdf_poputils(pdf, first=first, last=last)
        except Exception as error:
            logger.debug(f'{pdf}: pdftotext failed ({error})')
    return text


def readpdf_image(pdf, first=None, last=None):
    import subprocess as sp

    if not os.path.isfile(pdf):
        raise ValueError(repr(pdf) + ": not a file")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmpbase = os.path.join(tmpdir, 'pdf')
        tmppng = tmpbase + '.png'
        tmptxt = tmpbase + '.txt'

        # 1st create a .png image from the uniq pdf file
        cmd = ['pdftoppm', '-singlefile', '-png', '-q']
        if first is not None: cmd.extend(['-f', str(first)])
        if last is not None: cmd.extend(['-l', str(last)])
        cmd.extend([pdf, tmpbase])
        logger.debug(' '.join(cmd))
        sp.check_call(cmd)

        # 2nd extract text from .png using tesseract
        cmd = ["tesseract", tmppng, tmpbase, "-l", "eng", "quiet"]
        logger.debug(' '.join(cmd))
        sp.check_call(cmd)

        return open(tmptxt).read()

# CrossRef DOI standard: /^10.\d{4,9}/[-._;()/:A-Z0-9]+$/i, and the SICI
# DOIs of articles before about 2005 (GSA, AGU, Wiley), which have one
# <...:...> group: 10.1130/0091-7613(2001)029<0239:mscosa>2.0.co;2,
# 10.1002/(sici)1097-4636(199709)36:3<398::aid-jbm14>3.0.co;2-f
_DOI_CHARS = r'[-._;()/:a-z0-9]'
_DOI = rf'10\.\d{{4,9}}/(?:{_DOI_CHARS}*<{_DOI_CHARS}*:{_DOI_CHARS}*>{_DOI_CHARS}+|{_DOI_CHARS}+)'
# any DOI not glued to a preceding word, number or dot (bare DOIs included:
# Science and AGU print the article's DOI alone on a line)
REGEXP = re.compile(rf'(?<![\w.\-])({_DOI})')
# DOI introduced by a "doi" label or a doi.org URL
LABELED_REGEXP = re.compile(rf'(?:doi:?\s*|doi\.org/)({_DOI})')
ARXIV = re.compile(r'arxiv:\s*(\d{4}\.\d{4,5})')
# the Publisher Item Identifier of an Elsevier article before about 2005,
# printed in its header (PII S0016-7037(98)00180-X), sometimes letter-spaced
# (PII: S 0 0 1 2 - 8 2 1 X ( 0 1 ) ...): its DOI is 10.1016/<PII>
PII = re.compile(r's\d{4}-\d{3}[\dx]\(\d{2}\)\d{5}-[\dx]')
_PII_LABELED = re.compile(r'\bpii:?\s*(s(?: ?[\dx()\-]){20})')


# the file names that publishers give to a PDF, and the DOI each stands for
_NAME_DOIS = [
    # Nature Portfolio: 358485a0 (until about 1997), 33391 and 990069 (about 1998-2000), 35013033, nature01297,
    # ngeo277, sdata.2015.29, s41598-017-15637-6
    (re.compile(r'(\d{6}[a-z]\d|\d{5,6}|35\d{6}|(?:nature|ncomms|nclimate|ngeo|nphys|nmat|nchem|nbt|nmeth|ng|nn|nm|srep|sdata|npjclimatsci)\.?\d{2,8}(?:\.\d+)?'
                r'|s4\d{4}-\d{3}-\d{4,5}-[\da-z])'), '10.1038/'),
    # Science: science.1072376, science.289.5485.1719, sciadv.abf7787
    (re.compile(r'((?:science|sciadv)\.[a-z\d]+(?:\.\d+)*)'), '10.1126/'),
    # Springer (after Nature, for its s41598-... names): s00382-005-0009-4, s003820050278 (before about
    # 2002), BF00028046 (older articles)
    (re.compile(r'(s\d{5}-\d{3}-\d{4,5}-[\dx]|s\d{12}|bf\d{8})'), '10.1007/'),
]
# Elsevier: 1-s2.0-<PII>-main, the PII without punctuation; only those of articles before about 2005, whose
# DOI is 10.1016/<PII> (then 10.1016/j.<journal>...): 0025322786901234, S0012821X99001168
_NAME_PII = re.compile(r'1-s2\.0-(\d{7}[\dx]\d{7}[\da-z]|s\d{7}[\dx](?:9\d|0[0-5])\d{5}[\dx])-main')


def _name_doi(file):
    """the DOI that the file name of a PDF stands for, as the publisher names
    it (10.1038/35013033 for 35013033.pdf, also `35013033 (1).pdf` of a
    browser), or None: a candidate, see confirm_doi"""
    stem = os.path.splitext(os.path.basename(file))[0].lower()
    stem = re.sub(r' ?\(\d+\)$', '', stem)
    for pattern, prefix in _NAME_DOIS:
        match = pattern.fullmatch(stem)
        if match:
            return prefix + match.group(1)
    match = _NAME_PII.fullmatch(stem)
    if match:
        pii = match.group(1)
        s, n = ('s', pii[1:]) if pii.startswith('s') else ('', pii)
        return f'10.1016/{s}{n[:4]}-{n[4:8]}({n[8:10]}){n[10:15]}-{n[15]}'
    return None


def _pii_dois(txt):
    "the DOIs 10.1016/<PII> of the PIIs of a text (lower case), in order, without repeats"
    piis = (m.replace(' ', '') for m in _PII_LABELED.findall(txt))
    return list(dict.fromkeys('10.1016/' + p for p in piis if PII.fullmatch(p)))

def _parse_doi_from_metadata_string(metadata):
    """Extract DOI from XMP metadata string."""
    patterns = [
        r'<prism:doi>(10\.\d{4,9}/[-._;()/:a-z0-9]+)</prism:doi>',
        r'<dc:identifier>doi:(10\.\d{4,9}/[-._;()/:a-z0-9]+)</dc:identifier>',
        r'<pdfx:doi>(10\.\d{4,9}/[-._;()/:a-z0-9]+)</pdfx:doi>',
        r'<crossmark:DOI>(10\.\d{4,9}/[-._;()/:a-z0-9]+)</crossmark:DOI>',
    ]
    for pattern in patterns:
        match = re.search(pattern, metadata, re.IGNORECASE)
        if match:
            return match.group(1)
    return None

def _parse_doi_from_info_fields(fields):
    """DOI in the document info fields (subject, keywords, title), which
    are free text: cleaned as a DOI of the text (lower case, no trailing
    period...)"""
    for key in ['subject', 'keywords', 'title']:
        value = _normalize_doi_text(fields.get(key) or '')
        doi_match = re.search(_DOI, value)
        if doi_match:
            try:
                return _clean_doi(doi_match.group(0))
            except DOIParsingError:
                continue
    return None


def parse_doi_from_pdf_metadata_poppler(pdf_path):
    """Extract DOI from PDF metadata using pdfinfo (poppler-utils)."""
    import subprocess as sp
    try:
        result = sp.run(['pdfinfo', pdf_path], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            fields = dict(line.split(':', 1) for line in result.stdout.splitlines() if ':' in line)
            doi = _parse_doi_from_info_fields({k.strip().lower(): v.strip() for k, v in fields.items()})
            if doi:
                return doi
        result = sp.run(['pdfinfo', '-meta', pdf_path],
                       capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return _parse_doi_from_metadata_string(result.stdout)
    except Exception:
        pass
    return None

def parse_doi_from_pdf_metadata_pymupdf(pdf_path):
    """Extract DOI from PDF metadata using PyMuPDF."""
    import pymupdf

    with pymupdf.open(pdf_path) as doc:
        metadata = doc.metadata

        # Try direct metadata fields first
        if metadata:
            doi = _parse_doi_from_info_fields(metadata)
            if doi:
                return doi

        # Fall back to XMP metadata; a damaged one (e.g. its reference is not a stream) is none
        try:
            xmp = doc.get_xml_metadata() if hasattr(doc, 'get_xml_metadata') else doc.xref_get_key(-1, "Metadata")
        except Exception as error:
            logger.debug(f'{pdf_path}: XMP metadata not read ({error})')
            xmp = None
        if xmp:
            xmp_str = xmp if isinstance(xmp, str) else xmp.decode('utf-8', errors='ignore')
            return _parse_doi_from_metadata_string(xmp_str)


def pdf_info_text(pdf_path):
    """the title, subject and keywords of the PDF's document info, one per
    line ('' when they cannot be read): where some PDFs have their PII
    (title 'PII: S0012-821X(01)00316-8'), see parse_dois"""
    try:
        try:
            import pymupdf
            with pymupdf.open(pdf_path) as doc:
                fields = doc.metadata or {}
        except ImportError:
            import subprocess as sp
            result = sp.run(['pdfinfo', pdf_path], capture_output=True, text=True, timeout=5)
            fields = {k.strip().lower(): v.strip() for k, v in
                      (line.split(':', 1) for line in result.stdout.splitlines() if ':' in line)}
    except Exception as error:
        logger.debug(f'{pdf_path}: document info not read ({error})')
        return ''
    return '\n'.join(fields.get(key) or '' for key in ['title', 'subject', 'keywords'])


def parse_doi_from_pdf_metadata(pdf_path):
    """Extract DOI from PDF metadata (tries pymupdf, falls back to poppler)."""
    # Try pymupdf first (no subprocess overhead)

    try:
        return parse_doi_from_pdf_metadata_pymupdf(pdf_path)
    except ImportError:
        # Fall back to poppler-utils
        return parse_doi_from_pdf_metadata_poppler(pdf_path)

# DOI prefixes of data repositories (Zenodo, Dryad, figshare, USGS, SEANOE,
# PANGAEA, NSIDC): a data DOI cited in a paper (abstract, data availability
# statement) is not the paper's own DOI
DATA_REPOSITORY_PREFIXES = ('10.5281', '10.5061', '10.6084', '10.5066', '10.17882', '10.1594', '10.5067')

def is_data_repository_doi(doi):
    return doi.lower().split('/')[0] in DATA_REPOSITORY_PREFIXES


def _normalize_doi_text(txt):
    # Remove invisible Unicode characters and normalize dashes and slashes
    # U+200B: zero-width space, U+00AD: soft hyphen, U+2013: en-dash, U+2014: em-dash
    # \x02: STX (Start of Text) sometimes used instead of slash in PDFs
    txt_clean = txt.replace('\u200b', '').replace('\xad', '').replace('\u2013', '-').replace('\u2014', '-').replace('\x02', '/')
    txt_lower = txt_clean.lower()

    # Handle DOI split at "10.\n<registrant>" (e.g., "10.\n1073/pnas.123")
    # Requires 4-9 digits (valid registrant) followed by slash
    txt_lower = re.sub(r'(10\.)\s*\n\s*(\d{4,9}/)', r'\1\2', txt_lower)

    # Special case: PNAS DOIs may be split at "10.1073/pnas. \n<digits>"
    # This is a very specific pattern that's safe to join
    txt_lower = re.sub(r'(10\.1073/pnas\.)\s*\n\s*(\d)', r'\1\2', txt_lower)

    # Handle DOIs split at dash-newline-alphanumeric (common in many publishers)
    # e.g., "10.1175/jcli-d-21-\n0636.1", "10.1175/JCLI-\nD-17-0112.s1"
    txt_lower = re.sub(r'(10\.\d{4,9}/[-._;()/:a-z0-9]+-)\s*\n\s*([a-z0-9])', r'\1\2', txt_lower)

    # Don't join across newlines generally - it causes more problems than it solves
    # The newline naturally stops incorrect matches from extending into following text
    return txt_lower


def _pick_doi(matches, txt_lower):
    """the most likely article DOI among the regexp matches (in order of appearance)"""
    # Start with first match as default
    doi = matches[0]

    # Prefer DOIs that appear in full URL context (e.g., www.pnas.org/cgi/doi/10.1073/...)
    # These are more likely to be the article's own DOI rather than citations
    if len(matches) > 1:
        url_patterns = [
            r'www\.[a-z]+\.org/[a-z/]+/(10\.\d{4,9}/[-._;()/:a-z0-9]+)',
            r'doi\.org/(10\.\d{4,9}/[-._;()/:a-z0-9]+)',
            r'dx\.doi\.org/(10\.\d{4,9}/[-._;()/:a-z0-9]+)',
        ]
        for pattern in url_patterns:
            url_matches = re.findall(pattern, txt_lower)
            # If any of our DOI matches appear in a URL, prefer the first one
            for doi_match in matches:
                if doi_match in url_matches:
                    doi = doi_match
                    break
            if doi in url_matches:  # Found a URL match, stop searching patterns
                break

    # If multiple matches and first is supplemental, prefer non-supplemental with same base
    # e.g., prefer "10.1175/jcli-d-16-0271.1" over "10.1175/jcli-d-16-0271.s1"
    if len(matches) > 1 and doi == matches[0]:
        # Check if first match is supplemental (.s<digit>)
        if re.search(r'\.s\d+\.?$', matches[0]):
            # Look for non-supplemental version with same base
            base = re.sub(r'\.s\d+\.?$', '', matches[0])
            for m in matches[1:]:
                if m.startswith(base) and not re.search(r'\.s\d+\.?$', m):
                    doi = m
                    break

    return doi


def _clean_doi(doi):
    # Remove non-DOI suffixes: known publisher paths and common junk
    # Strategy: if we find these patterns, remove them AND everything after
    suffixes = [
        # Publisher-specific paths
        '/-/dcsupplemental',
        '/-/dc',
        # Springer prints "(0123456789().,-volV)" right after the DOI
        '(0123456789',
        # Common file extension
        '.pdf',
        # Document status markers that clearly shouldn't be in DOI
        'preprint',
        'received',
        'published',
        'edited',
        'advance',
        'full',
        'abstract',
        '-supplement',
        'supplement',
    ]

    doi_lower = doi.lower()
    for suffix in suffixes:
        pos = doi_lower.find(suffix)
        if pos > 0:  # Found suffix (not at start)
            # For word-only suffixes, ensure they follow a valid DOI character
            if suffix.isalpha():
                prev_char = doi[pos-1]
                # Accept if preceded by alphanumeric, dash, underscore, slash, or dot
                if prev_char.isalnum() or prev_char in '.-_/':
                    doi = doi[:pos]
                    break
            else:
                # Non-word suffixes (paths, extensions) - just cut
                doi = doi[:pos]
                break

    # Clean up trailing periods and colons
    doi = doi.rstrip('.:')

    # Strip unbalanced trailing ')' — DOIs can contain parens but they must be balanced
    # (e.g. 10.1175/1520-0493(1990)118<2228:WMGD>2.0.CO;2). When a DOI is wrapped in
    # parens in the source ("(doi:10.../1)" or a URL ending in ")"), the regex greedily
    # includes the closing paren; this fixes that.
    while doi.endswith(')') and doi.count(')') > doi.count('('):
        doi = doi[:-1]

    # Quality check
    if len(doi) <= 8:
        raise DOIParsingError('failed to extract doi: '+doi)

    return doi


def parse_dois(txt, tail='', pii=True, info='', name=''):
    """Return the DOIs found in the text, the most likely article DOI first.

    DOIs of data repositories (see DATA_REPOSITORY_PREFIXES) come last when
    other DOIs are present: they are cited by the paper, not the paper's own.

    tail is the end of the document (e.g. the cover page publishers append
    to the PDF): its labeled DOIs ("doi:", doi.org URL) are added after the
    DOIs of the text.

    An Elsevier PII in the document info of the PDF (`info`, see
    pdf_info_text) or in the text (see PII) gives the DOI 10.1016/<PII>, first:
    a convention of Elsevier, not a rule, so the caller checks it as any
    candidate (see confirm_doi); pii=False leaves it out (parse_doi).

    name is the path of the PDF: the DOI of its file name (see _name_doi) is
    added last.
    """
    pii_dois = _pii_dois(_normalize_doi_text(info + '\n' + txt)) if pii else []
    tail_dois = []
    for candidate in LABELED_REGEXP.findall(_normalize_doi_text(tail)):
        try:
            candidate = _clean_doi(candidate)
        except DOIParsingError:
            continue
        if candidate not in tail_dois:
            tail_dois.append(candidate)
    name_doi = _name_doi(name)
    if name_doi:
        tail_dois.append(name_doi)
    try:
        dois = _parse_dois(txt)
    except DOIParsingError:
        if not tail_dois and not pii_dois:
            raise
        dois = []
    return list(dict.fromkeys(pii_dois + dois + tail_dois))


def _parse_dois(txt):
    txt_lower = _normalize_doi_text(txt)
    matches = REGEXP.findall(txt_lower)

    if not matches:
        # Try arxiv pattern
        match = ARXIV.search(txt_lower)
        if match:
            return [f"10.48550/arXiv.{match.group(1)}"]

        raise DOIParsingError('no DOI found in the text')

    matches = list(dict.fromkeys(matches))  # unique, in order of appearance
    articles = [m for m in matches if not is_data_repository_doi(m)] or matches
    data = [m for m in matches if m not in articles]

    doi = _pick_doi(articles, txt_lower)
    candidates = [doi] + [m for m in articles if m != doi] + data

    dois = []
    for candidate in candidates:
        try:
            candidate = _clean_doi(candidate)
        except DOIParsingError as error:
            logger.debug(str(error))
            continue
        if candidate not in dois:
            dois.append(candidate)
    if not dois:
        raise DOIParsingError('failed to extract doi: '+doi)
    return dois


def parse_doi(txt):
    "the DOI of a text (check --fix-doi): no PII taken for a DOI, nothing checks it"
    return parse_dois(txt, pii=False)[0]


def isvaliddoi(doi):
    try:
        doi2 = parse_doi('doi:'+doi)
    except DOIParsingError:
        return False
    return doi.lower() == doi2.lower()


def pdftail(pdf):
    """text of the last page, if the pdf has more than one page
    (publishers such as AAAS append a cover page with the DOI)"""
    try:
        import pymupdf
    except ImportError:
        import subprocess as sp
        pages = re.search(r'^Pages:\s*(\d+)', sp.run(['pdfinfo', pdf], capture_output=True, text=True).stdout, re.M)
        if not pages or int(pages.group(1)) < 2:
            return ''
        return readpdf_poputils(pdf, first=int(pages.group(1)), last=int(pages.group(1)))
    with pymupdf.open(pdf) as document:
        if len(document) < 2:
            return ''
        return document[-1].get_text()


def pdfhead(pdf, maxpages=10, minwords=200, image=False):
    """
    read pdf header
    """
    i = 0
    txt = ''
    while len(txt.strip().split()) < minwords and i < maxpages:
        i += 1
        logger.debug('read pdf page: '+str(i))
        if image:
            txt += readpdf_image(pdf, first=i, last=i)
        else:
            txt += readpdf(pdf, first=i, last=i)
    return txt


def extract_pdf_doi(pdf, image=False):
    """The article's DOI: from the PDF metadata if present (trusted as is),
    otherwise the first DOI of the text whose title appears in the text
    (one crossref request per candidate)"""
    metadata_doi = parse_doi_from_pdf_metadata(pdf)
    if metadata_doi:
        return metadata_doi

    txt = pdfhead(pdf, image=image)
    tail = '' if image else pdftail(pdf)
    confirmed = confirm_doi(parse_dois(txt, tail, name=pdf), txt)  # the title is on the first page(s)
    if not confirmed:
        raise DOIParsingError('no DOI found whose title appears in the text')
    return confirmed[0]


def query_text(txt, max_query_words=200):
    # list of paragraphs
    paragraphs = re.split(r"\n\n", txt)

    # remove anything that starts with 'reference'
    query = []
    for p in paragraphs:
        if p.lower().startswith('reference'):
            continue
        query.append(p)

    query_txt = ' '.join(query)

    # limit overall length
    query_txt = ' '.join(query_txt.strip().split()[:max_query_words])

    if len(query_txt.split()) < 3:
        # a proper exception, not AssertionError: callers handle query failures
        raise ValueError('needs at least 3 query words, got: '+repr(query_txt))
    return query_txt


def _normalize_for_match(s):
    s = re.sub(r'<[^>]+>', '', s)  # markup in crossref titles, e.g. CO<sub>2</sub>
    return re.sub(r'[^a-z0-9]', '', to_ascii(s).lower())


# the least similarity (rapidfuzz's partial_ratio, 0-100) of a near match of a
# title: on two libraries (about 205,000 pairs of a PDF and the title of another
# paper) the highest was 97.0
TITLE_SIMILARITY = 98


def _title_match(title, txt, near=True):
    """True if a normalized title is in the text, as it is or (near) with an
    error or two of the text extraction (the prime of UK'37 read as a 0). A
    text shorter than the title has no near match: partial_ratio would look
    for the text in the title."""
    txt = _normalize_for_match(txt)
    if title in txt:
        return True
    if not near or len(txt) < len(title):
        return False
    from rapidfuzz.fuzz import partial_ratio
    return partial_ratio(title, txt, score_cutoff=TITLE_SIMILARITY) > 0


def title_in_text(title, txt, near=True):
    """True if the title appears in the text (ignoring case, accents, spacing
    and punctuation, so that line breaks and hyphenation do not matter),
    exactly or nearly (see _title_match; near=False: exactly)"""
    title = _normalize_for_match(title)
    if len(title) < 10:
        return True  # too short to tell
    return _title_match(title, txt, near)


MIN_TITLE_LENGTH = 20  # letters and digits, see title_in_text_strict

def title_in_text_strict(title, txt):
    """title_in_text, but a title of less than MIN_TITLE_LENGTH letters and
    digits is not found: it is too short to tell, where title_in_text lets it
    pass (OpenAlex has hits whose title is the name of a journal, or a word that
    any text has)"""
    title = _normalize_for_match(title)
    return len(title) >= MIN_TITLE_LENGTH and _title_match(title, txt)


def _without_citations(entry, txt):
    """the text without the title of the entry where the text cites the paper
    (a reference list: the PDF of an article that starts in the middle of a
    page has the references of the previous one).

    A citation: the first author with initials before the title, the year of
    the entry between them or after the title, and no author after the title
    (as in the paper itself), nor "cite" before it (how to cite this paper).
    And the first author nowhere else in the text: old Elsevier papers cite
    themselves under their abstract, after their byline."""
    title = _normalize_for_match(get_entry_val(entry, 'title', ''))
    year = get_entry_val(entry, 'year', '')
    families = family_names(get_entry_val(entry, 'author', ''))
    if len(title) < 10 or not year or not families:
        return txt
    family = to_ascii(families[0]).lower()
    # the characters of the normalized text, and where they are in the text
    txt = re.sub(r'<[^>]+>', '', txt)
    chars, where = [], []
    for i, c in enumerate(txt):
        for n in _normalize_for_match(c):
            chars.append(n)
            where.append(i)
    normalized = ''.join(chars)
    initials = r'(?:[A-Z]\. ?-?){1,4}|[A-Z]{1,3}\b'
    author = re.compile(rf'\b(?i:{re.escape(family)}),? (?:{initials})|\b(?:{initials}) ?(?i:{re.escape(family)})\b')
    kept, last = [], 0
    others = ''  # the text but the citations
    for match in re.finditer(re.escape(title), normalized):
        start, end = where[match.start()], where[match.end()-1] + 1
        before = to_ascii(' '.join(txt[max(0, start-200):start].split()))
        after = to_ascii(' '.join(txt[end:end+150].split()))
        authors = list(author.finditer(before))
        if not authors or re.search(r'\bcit(?:e|ation)\b', before, re.I):
            continue
        if re.search(rf'\b{re.escape(family)}\b', after, re.I):
            continue
        if year in before[authors[-1].end():] or year in after:
            kept.append(txt[last:start])
            others += ' ' + txt[last:max(last, start-200)]
            last = end
    if not kept:
        return txt
    others += ' ' + txt[last:]
    if re.search(rf'\b{re.escape(family)}\b', to_ascii(' '.join(others.split())), re.I):
        return txt
    return ' '.join(kept + [txt[last:]])


def entry_in_text(entry, txt, near=True):
    """True if the text is that of the paper of the entry: its title is in
    the text (see title_in_text) elsewhere than in a citation"""
    title = get_entry_val(entry, 'title', '')
    return title_in_text(title, txt, near) and title_in_text(title, _without_citations(entry, txt), near)


def _bibtex_entry(bibtex):
    entries = parse_string(bibtex).entries
    return entries[0] if entries else None


def _bibtex_title(bibtex):
    entry = _bibtex_entry(bibtex)
    return get_entry_val(entry, 'title', '') if entry else ''


def confirm_doi(dois, txt, failures=None):
    """The first candidate DOI whose title (from crossref) appears in the
    text, as (doi, bibtex), or None. A candidate whose title appears exactly
    goes before one whose title nearly does.

    A candidate is never accepted on faith: a DOI cited in the text, or the
    DOI of the previous article printed on the same page, is a valid DOI of
    another paper. DOIs without metadata or without title cannot be checked
    and are skipped. The requests that failed (RequestFailed) are appended
    to the list `failures`, when given.
    """
    nearly = None
    for doi in dois:
        try:
            bibtex = fetch_bibtex_by_doi(doi)
        except DOIRequestError as error:
            logger.info(f'{doi}: no metadata found ({error})')
            if isinstance(error, RequestFailed) and failures is not None:
                failures.append(error)
            continue
        title = _bibtex_title(bibtex)
        if not title:
            logger.info(f'{doi}: metadata without title, skip')
            continue
        entry = _bibtex_entry(bibtex)
        if entry_in_text(entry, txt, near=False):
            return doi, bibtex
        if nearly is None and entry_in_text(entry, txt):
            nearly = doi, bibtex
            continue
        logger.info(f'{doi}: title not found in the text: {title}')
    return nearly


def extract_txt_metadata(txt, search_doi=True, search_fulltext=False, max_query_words=200, scholar=False, openalex=False, tail='',
                         failures=None, info='', name=''):
    """
    extract metadata from text, by parsing and doi-query, or by fulltext query in crossref (default), google scholar or OpenAlex

    The result is accepted only if its title appears in txt (not in the tail:
    for most papers the last page is the reference list, where cited papers
    have both their title and DOI). Raise ValueError otherwise; its message
    says when a request failed (RequestFailed, also those of the list
    `failures` given by the caller) rather than nothing matched.
    """
    assert search_doi or search_fulltext, 'no search criteria specified for metadata'

    dois = []
    failures = [] if failures is None else failures

    if search_doi:
        try:
            logger.debug('parse doi')
            dois = parse_dois(txt, tail, info=info, name=name)
            logger.info('found doi(s): ' + ', '.join(dois))
        except DOIParsingError as error:
            logger.debug('doi parsing error: '+str(error))

        if dois:
            logger.debug('query bibtex by doi')
            confirmed = confirm_doi(dois, txt, failures)
            if confirmed:
                logger.debug('doi query successful')
                return confirmed[1]
            logger.warning('no DOI found whose title appears in the text: ' + ', '.join(dois))

    if search_fulltext:
        logger.debug('query bibtex by fulltext')
        try:
            query_txt = query_text(txt, max_query_words)
            if scholar:
                bibtex = fetch_bibtex_by_fulltext_scholar(query_txt)
            elif openalex:
                bibtex = fetch_bibtex_by_fulltext_openalex(
                    query_txt, accept=lambda title: title_in_text_strict(title, txt))
            else:
                bibtex = fetch_bibtex_by_fulltext_crossref(query_txt)
        except Exception as error:
            logger.warning(f'fulltext query failed: {error}')
            if isinstance(error, RequestFailed):
                failures.append(error)
        else:
            title = _bibtex_title(bibtex)
            if title and entry_in_text(_bibtex_entry(bibtex), txt):
                logger.debug('fulltext query successful')
                return bibtex
            logger.warning(f'fulltext query: title not found in the text: {title[:100]}')

    if failures:
        failure = failures[-1]
        raise ValueError(f'failed to extract metadata: {failure.site} did not answer ({failure.detail}): try again later')
    raise ValueError('failed to extract metadata: pass the DOI with --doi, or, without DOI, add the entry with --title, --author, --year... and the PDF with --attach')


def _metadata_from_pdf_contents(metadata_doi, read_text, search_doi=True, search_fulltext=True, **kw):
    """the network part of extract_pdf_metadata: read_text() returns the text
    of the first pages, of the last page, and of the document info (see
    pdf_info_text)"""
    # a DOI in the PDF metadata is the article's own: no need to parse the text
    failures = []
    if search_doi and metadata_doi:
        logger.info(f'found doi in pdf metadata: {metadata_doi}')
        try:
            return fetch_bibtex_by_doi(metadata_doi)
        except DOIRequestError as error:
            logger.warning(f'{metadata_doi}: no metadata found ({error}), search the text')
            if isinstance(error, RequestFailed):
                failures.append(error)
    txt, tail, info = read_text()
    return extract_txt_metadata(txt, search_doi, search_fulltext, tail=tail, failures=failures, info=info, **kw)


def extract_pdf_metadata(pdf, search_doi=True, search_fulltext=True, maxpages=10, minwords=200, image=False, **kw):
    metadata_doi = parse_doi_from_pdf_metadata(pdf) if search_doi else None
    read_text = lambda: (pdfhead(pdf, maxpages, minwords, image=image), '' if image else pdftail(pdf),
                         pdf_info_text(pdf))
    return _metadata_from_pdf_contents(metadata_doi, read_text, search_doi, search_fulltext, name=pdf, **kw)


def prefetch_pdf_metadata(pdfs, workers=3, search_doi=True, search_fulltext=True, **kw):
    """Fill the cache with the metadata of several PDFs, with up to `workers`
    requests at a time (crossref's limit), so that adding them one by one
    afterwards is fast. Errors and log messages are left to that second pass.
    """
    from concurrent.futures import ThreadPoolExecutor
    contents = []
    for pdf in pdfs:  # read in this thread: PyMuPDF is not thread-safe
        try:
            metadata_doi = parse_doi_from_pdf_metadata(pdf) if search_doi else None
            text = ('', '', '') if metadata_doi else (pdfhead(pdf), pdftail(pdf), pdf_info_text(pdf))
        except Exception:
            continue
        contents.append((metadata_doi, text, pdf))

    def fetch(content):
        metadata_doi, text, pdf = content
        try:
            _metadata_from_pdf_contents(metadata_doi, lambda: text, search_doi, search_fulltext, name=pdf, **kw)
        except Exception:
            pass

    logger.info(f'fetch the metadata of {len(contents)} PDFs')
    level = logger.level
    if logger.getEffectiveLevel() > logging.DEBUG:
        logger.setLevel(logging.CRITICAL)  # the second pass logs (with --debug, both do)
    try:
        with ThreadPoolExecutor(workers) as executor:
            list(executor.map(fetch, contents))
    finally:
        logger.setLevel(level)

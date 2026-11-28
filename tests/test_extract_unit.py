"""Unit tests for papers.extract and papers.fetch"""
import unittest
from unittest import mock

from papers.extract import (
    parse_doi,
    isvaliddoi,
    DOIParsingError,
    _parse_doi_from_metadata_string,
)
from papers.fetch import format_authors, map_crossref_to_bibtex_type, crossref_to_bibtex


class TestParseDoi(unittest.TestCase):

    def test_standard_doi(self):
        self.assertEqual(parse_doi('doi:10.5194/bg-8-515-2011'), '10.5194/bg-8-515-2011')

    def test_strips_doi_prefix(self):
        self.assertEqual(parse_doi('DOI:10.5194/test-2020'), '10.5194/test-2020')

    def test_normalizes_case(self):
        result = parse_doi('doi:10.5194/ESD-4-11-2013')
        self.assertEqual(result, '10.5194/esd-4-11-2013')

    def test_invalid_raises(self):
        with self.assertRaises(DOIParsingError):
            parse_doi('not a doi')

    def test_arxiv_conversion(self):
        result = parse_doi('arxiv:1234.5678')
        self.assertIn('10.48550', result)
        self.assertIn('1234.5678', result)

    def test_strips_unbalanced_trailing_paren(self):
        # DOI wrapped in parens — closing ')' must not be slurped
        self.assertEqual(parse_doi('(doi:10.1007/s00382-010-0904-1)'), '10.1007/s00382-010-0904-1')
        # URL ending in ')'
        self.assertEqual(parse_doi('http://dx.doi.org/10.1007/s00382-010-0904-1)'),
                         '10.1007/s00382-010-0904-1')

    def test_preserves_balanced_parens(self):
        # DOIs may legitimately contain balanced parens — must survive intact
        doi = '10.1234/foo(bar)baz'
        self.assertEqual(parse_doi('doi:'+doi), doi)
        # Trailing ')' that is part of a balanced pair must be kept
        doi = '10.1234/foo(bar)'
        self.assertEqual(parse_doi('doi:'+doi), doi)

    def test_sici_doi(self):
        "the SICI DOIs of older articles have a <...:...> group (GSA, AGU, Wiley)"
        from papers.extract import parse_dois
        txt = 'Geology\ndoi: 10.1130/0091-7613(2001)029<0239:MSCOSA>2.0.CO;2\n 2001;29;239-242\nGeology'
        self.assertEqual(parse_dois(txt), ['10.1130/0091-7613(2001)029<0239:mscosa>2.0.co;2'])
        doi = '10.1002/(sici)1097-4636(199709)36:3<398::aid-jbm14>3.0.co;2-f'
        self.assertEqual(parse_doi(f'see {doi}.'), doi)
        self.assertTrue(isvaliddoi(doi))
        # markup after a DOI is not part of it
        self.assertEqual(parse_doi('doi:10.1000/abc<b>bold</b>'), '10.1000/abc')


class TestIsvaliddoi(unittest.TestCase):

    def test_valid_doi(self):
        self.assertTrue(isvaliddoi('10.5194/bg-8-515-2011'))

    def test_invalid_returns_false(self):
        self.assertFalse(isvaliddoi('invalid'))
        self.assertFalse(isvaliddoi(''))

    def test_trailing_paren_invalid(self):
        # The DOI without the trailing paren is valid; with it, should be rejected
        self.assertTrue(isvaliddoi('10.1007/s00382-010-0904-1'))
        self.assertFalse(isvaliddoi('10.1007/s00382-010-0904-1)'))


class TestParseDoiFromMetadataString(unittest.TestCase):

    def test_prism_doi(self):
        meta = '<prism:doi>10.5194/bg-8-515-2011</prism:doi>'
        self.assertEqual(_parse_doi_from_metadata_string(meta), '10.5194/bg-8-515-2011')

    def test_dc_identifier_doi(self):
        meta = '<dc:identifier>doi:10.1029/2020GL090987</dc:identifier>'
        self.assertEqual(_parse_doi_from_metadata_string(meta), '10.1029/2020GL090987')

    def test_pdfx_doi(self):
        meta = '<pdfx:doi>10.1000/xyz123</pdfx:doi>'
        self.assertEqual(_parse_doi_from_metadata_string(meta), '10.1000/xyz123')

    def test_crossmark_doi(self):
        meta = '<crossmark:DOI>10.1234/example</crossmark:DOI>'
        self.assertEqual(_parse_doi_from_metadata_string(meta), '10.1234/example')

    def test_no_match_returns_none(self):
        self.assertIsNone(_parse_doi_from_metadata_string('no doi here'))
        self.assertIsNone(_parse_doi_from_metadata_string(''))


class TestParseDoiFromInfoFields(unittest.TestCase):

    def test_cleaned_as_in_the_text(self):
        from papers.extract import _parse_doi_from_info_fields, parse_dois
        subject = 'Journal X. doi:10.1000/ABC.123.'
        self.assertEqual(_parse_doi_from_info_fields({'subject': subject}), '10.1000/abc.123')
        self.assertEqual(parse_dois(subject), ['10.1000/abc.123'])

    def test_too_short_is_passed_over(self):
        from papers.extract import _parse_doi_from_info_fields
        self.assertEqual(_parse_doi_from_info_fields({'subject': 'doi:10.1000/.', 'title': 'doi:10.1000/Title-1'}),
                         '10.1000/title-1')


class TestFormatAuthors(unittest.TestCase):

    def test_single_author(self):
        authors = [{"given": "John", "family": "Doe"}]
        self.assertEqual(format_authors(authors), "Doe, John")

    def test_multiple_authors(self):
        authors = [
            {"given": "Alice", "family": "Smith"},
            {"given": "Bob", "family": "Jones"},
        ]
        self.assertEqual(format_authors(authors), "Smith, Alice and Jones, Bob")

    def test_missing_given(self):
        authors = [{"family": "Einstein"}]
        self.assertEqual(format_authors(authors), "Einstein, ")

    def test_empty_list(self):
        self.assertEqual(format_authors([]), "")

    def test_names_in_one_piece(self):
        # DataCite records at doi.org (CSL): literal names; crossref: organizations as name
        authors = [{"literal": "Birks, H.John B."}, {"literal": "Heiri, Oliver"}, {"name": "IPCC"}]
        self.assertEqual(format_authors(authors), "Birks, H.John B. and Heiri, Oliver and {IPCC}")


class TestMapCrossrefToBibtexType(unittest.TestCase):

    def test_journal_article(self):
        self.assertEqual(map_crossref_to_bibtex_type("journal-article"), "article")

    def test_book(self):
        self.assertEqual(map_crossref_to_bibtex_type("book"), "book")

    def test_proceedings_article(self):
        self.assertEqual(map_crossref_to_bibtex_type("proceedings-article"), "inproceedings")

    def test_conference_paper(self):
        self.assertEqual(map_crossref_to_bibtex_type("conference-paper"), "inproceedings")

    def test_unknown_maps_to_misc(self):
        self.assertEqual(map_crossref_to_bibtex_type("unknown-type"), "misc")


class TestCrossrefToBibtex(unittest.TestCase):
    """Unit tests for crossref_to_bibtex with mock message dicts (no network)."""

    def test_minimal_message(self):
        msg = {
            "type": "journal-article",
            "title": ["Test Title"],
            "author": [{"given": "A.", "family": "Author"}],
            "DOI": "10.1234/test",
        }
        bib = crossref_to_bibtex(msg)
        self.assertIn("@article{", bib)
        self.assertIn("Test Title", bib)
        self.assertIn("Author, A.", bib)
        self.assertIn("10.1234/test", bib)

    def test_book_type(self):
        msg = {
            "type": "book",
            "title": ["A Book"],
            "author": [{"given": "B.", "family": "Writer"}],
            "DOI": "10.5678/book",
        }
        bib = crossref_to_bibtex(msg)
        self.assertIn("@book{", bib)

    BASE = {"type": "journal-article", "DOI": "10.1/x", "title": ["T"], "author": [{"family": "S", "given": "J"}],
            "issued": {"date-parts": [[2000]]}, "container-title": ["J"]}

    def test_empty_title_and_container_title(self):
        bib = crossref_to_bibtex({**self.BASE, "title": [], "container-title": []})
        self.assertNotIn("title", bib)
        self.assertNotIn("journal", bib)
        self.assertIn("year = {2000}", bib)
        self.assertNotIn("isbn", crossref_to_bibtex({**self.BASE, "type": "book", "ISBN": []}))

    def test_institution_list(self):
        self.assertIn("institution = {A}", crossref_to_bibtex({**self.BASE, "type": "report", "institution": [{"name": "A"}]}))
        self.assertIn("school = {A}", crossref_to_bibtex({**self.BASE, "type": "thesis", "institution": [{"name": "A"}]}))
        self.assertIn("institution = {A}", crossref_to_bibtex({**self.BASE, "type": "report", "institution": {"name": "A"}}))
        self.assertNotIn("institution", crossref_to_bibtex({**self.BASE, "type": "report", "institution": []}))

    def test_date_without_year(self):
        self.assertIn("year = {0000}", crossref_to_bibtex({**self.BASE, "issued": {"date-parts": [[None]]}}))
        self.assertIn("year = {0000}", crossref_to_bibtex({**self.BASE, "issued": None}))
        self.assertIn("year = {0000}", crossref_to_bibtex({**self.BASE, "issued": {"date-parts": []}}))
        # a date without year is passed over for the next one
        self.assertIn("year = {2000}", crossref_to_bibtex({**self.BASE, "published-print": {"date-parts": [[None]]}}))


class TestQueryText(unittest.TestCase):

    def test_too_short_raises_valueerror(self):
        # used to be an AssertionError, which callers do not handle
        from papers.extract import query_text
        with self.assertRaises(ValueError):
            query_text("one two")

    def test_enough_words(self):
        from papers.extract import query_text
        self.assertEqual(query_text("one two three"), "one two three")


class TestCollectPdfFiles(unittest.TestCase):

    def test_collect(self):
        import os, tempfile
        from pathlib import Path
        from papers.cli.fetch_cmds import _collect_pdf_files
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "a.pdf"), "w").write("x")
            open(os.path.join(d, "b.PDF"), "w").write("x")   # case-insensitive
            open(os.path.join(d, "notes.txt"), "w").write("x")
            sub = os.path.join(d, "sub")
            os.makedirs(sub)
            open(os.path.join(sub, "c.pdf"), "w").write("x")

            # plain files pass through, several at once
            self.assertEqual(_collect_pdf_files(["x.pdf", "y.pdf"]), ["x.pdf", "y.pdf"])

            # directories require recursive
            with self.assertRaises(ValueError):
                _collect_pdf_files([d])

            found = _collect_pdf_files([d], recursive=True)
            names = sorted(Path(f).name for f in found)
            self.assertEqual(names, ["a.pdf", "b.PDF", "c.pdf"])


# first page of a Copernicus preprint as extracted by pymupdf: the stamped
# header (with the article DOI) comes after the manuscript text, which cites a
# data DOI in the abstract
ESSD_TEXT = """A gridded dataset of something important
Author One, Author Two
Abstract. We present a dataset of something important. The data are available
at https://doi.org/10.5281/zenodo.15385035 (One and Two, 2025).
1 Introduction
Something important has been measured for a long time.
https://doi.org/10.5194/essd-2025-300
Preprint. Discussion started: 10 July 2025
"""


class TestParseDoiCandidates(unittest.TestCase):

    def test_prefers_article_doi_over_data_repository(self):
        self.assertEqual(parse_doi(ESSD_TEXT), '10.5194/essd-2025-300')

    def test_candidates_ordered(self):
        from papers.extract import parse_dois
        self.assertEqual(parse_dois(ESSD_TEXT), ['10.5194/essd-2025-300', '10.5281/zenodo.15385035'])

    def test_elsevier_pii(self):
        "an Elsevier PII printed in the header gives the DOI 10.1016/<PII>, first"
        from papers.extract import parse_dois
        txt = 'Pergamon\nPII S0016-7037(98)00180-X\nAssessment of sea surface temperature'
        self.assertEqual(parse_dois(txt), ['10.1016/s0016-7037(98)00180-x'])
        txt += '\nSee doi:10.1029/98pa02318.'
        self.assertEqual(parse_dois(txt), ['10.1016/s0016-7037(98)00180-x', '10.1029/98pa02318'])
        # letter-spaced
        txt = 'reserved.\nPII: S 0 0 1 2 - 8 2 1 X ( 0 1 ) 0 0 3 1 6 - 8\n* Corresponding'
        self.assertEqual(parse_dois(txt), ['10.1016/s0012-821x(01)00316-8'])
        # in the document info of the PDF (its title), before those of the text
        self.assertEqual(parse_dois('no identifier', info='PII: S0012-821X(01)00316-8'),
                         ['10.1016/s0012-821x(01)00316-8'])
        # parse_doi (check --fix-doi) does not take a PII for a DOI
        with self.assertRaises(DOIParsingError):
            parse_doi('PII S0016-7037(98)00180-X')

    def test_data_repository_doi_alone_is_kept(self):
        txt = 'Data: https://doi.org/10.5281/zenodo.15385035 and nothing else'
        self.assertEqual(parse_doi(txt), '10.5281/zenodo.15385035')

    def test_url_context_preference_ignores_data_repository(self):
        # the article DOI is not in a URL, the data DOI is
        txt = 'doi:10.5194/essd-2025-300\nData: https://doi.org/10.5281/zenodo.15385035'
        self.assertEqual(parse_doi(txt), '10.5194/essd-2025-300')


class TestExtractTxtMetadataCandidates(unittest.TestCase):
    """metadata lookup over several DOI candidates (crossref is mocked)"""

    def _bibtex(self, doi, title, author='One, Author and Two, Author'):
        return f"@article{{{doi},\n author = {{{author}}},\n doi = {{{doi}}},\n title = {{{title}}},\n year = {{2025}}\n}}"

    def test_article_doi_fetched_first(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        fetch = mock.Mock(return_value=self._bibtex('10.5194/essd-2025-300', 'A gridded dataset of something important'))
        with mock.patch('papers.extract.fetch_bibtex_by_doi', fetch):
            bibtex = extract_txt_metadata(ESSD_TEXT, search_doi=True, search_fulltext=False)
        self.assertIn('A gridded dataset of something important', bibtex)
        fetch.assert_called_once_with('10.5194/essd-2025-300')

    def test_next_candidate_on_request_error(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        from papers.fetch import DOIRequestError
        txt = 'see https://doi.org/10.1234/not-registered and https://doi.org/10.5678/registered-paper\nThe registered paper'
        def fetch(doi):
            if doi == '10.1234/not-registered':
                raise DOIRequestError(doi)
            return self._bibtex(doi, 'The registered paper')
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=fetch):
            bibtex = extract_txt_metadata(txt, search_doi=True, search_fulltext=False)
        self.assertIn('10.5678/registered-paper', bibtex)

    def test_crossref_record_with_empty_title_is_skipped(self):
        # crossref_to_bibtex used to raise IndexError, which stopped the whole extraction
        from unittest import mock
        from papers.extract import extract_txt_metadata
        txt = 'cites https://doi.org/10.1000/untitled then https://doi.org/10.1000/titled\nThe Titled Paper'
        records = {'10.1000/untitled': {'DOI': '10.1000/untitled', 'type': 'journal-article', 'title': []},
                   '10.1000/titled': {'DOI': '10.1000/titled', 'type': 'journal-article', 'title': ['The Titled Paper']}}
        with mock.patch('papers.fetch.fetch_doi_metadata', side_effect=lambda doi: records[doi]):
            bibtex = extract_txt_metadata(txt, search_doi=True, search_fulltext=False)
        self.assertIn('10.1000/titled', bibtex)

    def test_prefers_candidate_whose_title_is_in_text(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        txt = 'Building on earlier work (doi:10.1000/earlier-work), we present\nThe Actual Paper Title\nhttps://doi.org/10.1000/actual-paper'
        titles = {'10.1000/earlier-work': 'Some Earlier Work', '10.1000/actual-paper': 'The Actual Paper Title'}
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=lambda doi: self._bibtex(doi, titles[doi])):
            bibtex = extract_txt_metadata(txt, search_doi=True, search_fulltext=False)
        self.assertIn('10.1000/actual-paper', bibtex)
        self.assertNotIn('earlier-work', bibtex)

    def test_metadata_without_title_or_author_is_skipped(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        txt = 'https://doi.org/10.1000/empty-record then https://doi.org/10.1000/complete-record\nComplete Record Title'
        def fetch(doi):
            if doi == '10.1000/empty-record':
                return f"@misc{{{doi},\n doi = {{{doi}}}\n}}"
            return self._bibtex(doi, 'Complete Record Title')
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=fetch):
            bibtex = extract_txt_metadata(txt, search_doi=True, search_fulltext=False)
        self.assertIn('10.1000/complete-record', bibtex)

    def test_unregistered_dois_fail(self):
        # a DOI without metadata cannot be checked against the text: no bare entry
        from unittest import mock
        from papers.extract import extract_txt_metadata
        from papers.fetch import DOIRequestError
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=DOIRequestError('nope')):
            with self.assertLogs('papers', level='WARNING'):
                with self.assertRaises(ValueError):
                    extract_txt_metadata(ESSD_TEXT, search_doi=True, search_fulltext=False)

    def test_fulltext_query_error_fails(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        from papers.fetch import DOIRequestError
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=DOIRequestError('nope')), \
                mock.patch('papers.extract.fetch_bibtex_by_fulltext_crossref', side_effect=ValueError('crossref down')):
            with self.assertLogs('papers', level='WARNING'):
                with self.assertRaises(ValueError):
                    extract_txt_metadata(ESSD_TEXT, search_doi=True, search_fulltext=True)

    def test_fulltext_search_when_no_doi_has_metadata(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        from papers.fetch import DOIRequestError
        fulltext = mock.Mock(return_value=self._bibtex('10.5194/essd-2025-300', 'A gridded dataset of something important'))
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=DOIRequestError('nope')), \
                mock.patch('papers.extract.fetch_bibtex_by_fulltext_crossref', fulltext):
            bibtex = extract_txt_metadata(ESSD_TEXT, search_doi=True, search_fulltext=True)
        fulltext.assert_called_once()
        self.assertIn('Author', bibtex)


# Science print layout: page 1 ends the previous article (with its DOI) and the
# article's own DOI is printed alone under the dates; the cover page appended
# by science.org carries "DOI: ..."
SCIENCE_HEAD = """References and Notes
1. J. H. Mercer, Nature 271, 321 (1978).
21 September 2006; accepted 23 November 2006
10.1126/science.1000001
The Sea-Level Fingerprint of
West Antarctic Collapse
Jerry X. Mitrovica, Natalya Gomez, Peter U. Clark
29 September 2008; accepted 20 November 2008
10.1126/science.1000002
"""
SCIENCE_TAIL = """The Sea-Level Fingerprint of West Antarctic Collapse
View the article online
https://www.science.org/doi/10.1126/science.1000002
Science 323 (5915), . DOI: 10.1126/science.1000002
"""


class TestTextDoiCandidates(unittest.TestCase):

    def test_bare_doi_on_its_own_line(self):
        from papers.extract import parse_dois
        self.assertEqual(parse_dois('research article\n10.1002/2014JC009976\nPreliminary analysis'),
                         ['10.1002/2014jc009976'])

    def test_doi_glued_to_a_word_or_number_is_ignored(self):
        with self.assertRaises(DOIParsingError):
            parse_doi('page x10.1234/abc and 2010.1234/abc')

    def test_springer_glued_suffix(self):
        self.assertEqual(parse_doi('https://doi.org/10.1007/s10712-019-09525-z(0123456789().,-volV)(0123456789().,-volV)'),
                         '10.1007/s10712-019-09525-z')

    def test_nsidc_is_a_data_repository(self):
        from papers.extract import parse_dois
        self.assertEqual(parse_dois('data (dois: 10.5067/abcdef) and doi:10.1000/article'),
                         ['10.1000/article', '10.5067/abcdef'])

    def test_tail_labeled_dois_come_after_the_text_dois(self):
        from papers.extract import parse_dois
        self.assertEqual(parse_dois(SCIENCE_HEAD, SCIENCE_TAIL),
                         ['10.1126/science.1000001', '10.1126/science.1000002'])

    def test_tail_unlabeled_dois_are_ignored(self):
        from papers.extract import parse_dois
        self.assertEqual(parse_dois('doi:10.1000/article', 'J. Geophys. Res. 108, 10.1029/2001jb000679'),
                         ['10.1000/article'])

    def test_tail_only(self):
        from papers.extract import parse_dois
        self.assertEqual(parse_dois('no doi here', SCIENCE_TAIL), ['10.1126/science.1000002'])


class TestTitleCheck(unittest.TestCase):
    """a DOI or fulltext result is accepted only if its title is in the text (crossref is mocked)"""

    def _bibtex(self, doi, title):
        return f"@article{{{doi},\n author = {{One, Author}},\n doi = {{{doi}}},\n title = {{{title}}},\n year = {{2009}}\n}}"

    def test_previous_article_doi_is_rejected(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        titles = {'10.1126/science.1000001': 'A Semi-Empirical Approach to Projecting Future Sea-Level Rise',
                  '10.1126/science.1000002': 'The Sea-Level Fingerprint of West Antarctic Collapse'}
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=lambda doi: self._bibtex(doi, titles[doi])):
            bibtex = extract_txt_metadata(SCIENCE_HEAD, search_fulltext=False, tail=SCIENCE_TAIL)
        self.assertIn('10.1126/science.1000002', bibtex)

    def test_single_doi_with_another_title_is_rejected(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        with mock.patch('papers.extract.fetch_bibtex_by_doi', return_value=self._bibtex('10.1000/x', 'Some Other Paper Entirely')):
            with self.assertLogs('papers', level='WARNING'):
                with self.assertRaises(ValueError):
                    extract_txt_metadata('doi:10.1000/x\nThe Real Title Of This Paper', search_fulltext=False)

    def test_fulltext_result_with_another_title_is_rejected(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        fulltext = mock.Mock(return_value=self._bibtex('10.1126/sciadv.abf7787',
            'Rapid postglacial rebound amplifies global sea level rise following West Antarctic Ice Sheet collapse'))
        with mock.patch('papers.extract.fetch_bibtex_by_fulltext_crossref', fulltext):
            with self.assertLogs('papers', level='WARNING'):
                with self.assertRaises(ValueError):
                    extract_txt_metadata('The Sea-Level Fingerprint of West Antarctic Collapse',
                                         search_doi=True, search_fulltext=True)

    def test_title_markup_and_accents_are_ignored(self):
        from papers.extract import title_in_text
        self.assertTrue(title_in_text('Ocean CO<sub>2</sub> uptake in the Weddell Sea', 'Ocean CO2 uptake\nin the Weddell Sea'))
        self.assertTrue(title_in_text('Évolution du niveau de la mer', 'EVOLUTION DU NI-\nVEAU DE LA MER'))

    TITLE = ('New insights into the glacial latitudinal temperature gradients in the North Atlantic. '
             'Results from UK′37 sea surface temperatures and terrigenous inputs')
    TEXT = TITLE.replace('UK′37', 'UK0\n37') + '\nEva Calvo, Joan Villanueva\nAbstract'

    def test_near_match(self):
        "an error of the text extraction in the title (a prime read as a 0)"
        from papers.extract import title_in_text, title_in_text_strict
        self.assertTrue(title_in_text(self.TITLE, self.TEXT))
        self.assertTrue(title_in_text_strict(self.TITLE, self.TEXT))
        self.assertFalse(title_in_text(self.TITLE, self.TEXT, near=False))
        # another title, however close, and a text that is a part of the title
        self.assertFalse(title_in_text(self.TITLE.replace('North Atlantic', 'South Pacific'), self.TEXT))
        self.assertFalse(title_in_text(self.TITLE, 'new insights into the glacial'))
        self.assertFalse(title_in_text(self.TITLE, ''))

    def test_exact_before_near(self):
        "confirm_doi: a candidate with the exact title goes before an earlier one with a near title"
        from unittest import mock
        from papers.extract import confirm_doi
        titles = {'10.1/near': self.TITLE, '10.1/exact': 'Eva Calvo, Joan Villanueva'}
        with mock.patch('papers.extract.fetch_bibtex_by_doi',
                        side_effect=lambda doi: '@article{a, title={%s}}' % titles[doi]):
            self.assertEqual(confirm_doi(['10.1/near', '10.1/exact'], self.TEXT)[0], '10.1/exact')
            self.assertEqual(confirm_doi(['10.1/near'], self.TEXT)[0], '10.1/near')


    CITED = ('5. Jeffery, C. A. & Austin, P. H. Homogeneous nucleation of supercooled water: results from a new\n'
             'equation of state. J. Geophys. Res. 102, 25269-25279 (1997).\n')
    CITED_BIBTEX = ('@article{x, author={Jeffery, C. A. and Austin, P. H.}, year={1997}, doi={10.1/cited},\n'
                    ' title={Homogeneous nucleation of supercooled water: Results from a new equation of state}}')
    PAGE = CITED + 'Past temperature of surface ocean waters\nH. Elderfield & G. Ganssen\n'

    def test_cited_title_is_not_the_paper(self):
        "the page starts with the references of the previous article"
        from unittest import mock
        from papers.entries import parse_string
        from papers.extract import entry_in_text, extract_txt_metadata
        entry = parse_string(self.CITED_BIBTEX).entries[0]
        title = 'Homogeneous nucleation of supercooled water: results from a new equation of state'
        self.assertFalse(entry_in_text(entry, self.PAGE))
        # the year before the title, the initials before the name
        self.assertFalse(entry_in_text(entry, f'C.A. Jeffery, P.H. Austin (1997). {title}. J. Geophys. Res.'))
        # the paper itself: its title, also cited in its header, or with an author after it
        self.assertTrue(entry_in_text(entry, self.PAGE + title))
        self.assertTrue(entry_in_text(entry, f'Citation: Jeffery, C. A., {title}, J. Geophys. Res., 1997'))
        self.assertTrue(entry_in_text(entry, f'C. A. Jeffery et al. / JGR\n{title}\nC. A. Jeffery, P. H. Austin\nReceived 1997'))
        # the paper itself, its heading badly extracted: it cites itself under its abstract
        self.assertTrue(entry_in_text(entry, 'HOMOGENEOUS NUCLE~ION\nC.A. JEFFERY and P.H. AUSTIN\nDepartment of Atmospheric Sciences, '
                                      + 'Vancouver, Canada ' * 12 + '\nABSTRACT\n' + self.CITED.replace('5. ', '') + 'We show'))
        with mock.patch('papers.extract.fetch_bibtex_by_fulltext_crossref', return_value=self.CITED_BIBTEX):
            with self.assertLogs('papers', level='WARNING'), self.assertRaises(ValueError):
                extract_txt_metadata(self.PAGE, search_fulltext=True)

    def test_doi_of_file_name(self):
        from papers.extract import DOIParsingError, parse_dois
        for name, doi in [('/x/35013033.pdf', '10.1038/35013033'), ('nature01297 (1).pdf', '10.1038/nature01297'),
                          ('358485a0.pdf', '10.1038/358485a0'),
                          ('1-s2.0-0025322786901234-main.pdf', '10.1016/0025-3227(86)90123-4'),
                          ('1-s2.0-0012821X8590072X-main (1).pdf', '10.1016/0012-821x(85)90072-x'),
                          ('1-s2.0-001670379500325T-main.pdf', '10.1016/0016-7037(95)00325-t'),
                          ('1-s2.0-S0012821X99001168-main.pdf', '10.1016/s0012-821x(99)00116-8'),
                          ('33391.pdf', '10.1038/33391'),
                          ('sdata.2015.29.pdf', '10.1038/sdata.2015.29'),
                          ('ngeo277.pdf', '10.1038/ngeo277'), ('s41598-017-15637-6.pdf', '10.1038/s41598-017-15637-6'),
                          ('science.289.5485.1719.pdf', '10.1126/science.289.5485.1719'),
                          ('s00382-005-0009-4.pdf', '10.1007/s00382-005-0009-4'),
                          ('s003820050278.pdf', '10.1007/s003820050278'), ('BF00028046.pdf', '10.1007/bf00028046')]:
            self.assertEqual(parse_dois('no doi', name=name), [doi])
            self.assertEqual(parse_dois('doi:10.1000/a', name=name), ['10.1000/a', doi])
        for name in '1-s2.0-S0012821X14007511-main.pdf', 'oppo2005.pdf', '20200101.pdf', 'science.pdf', 'nature.pdf':
            with self.assertRaises(DOIParsingError):
                parse_dois('no doi', name=name)


class TestExtractPdfMetadataFromPdfMetadata(unittest.TestCase):
    """a DOI in the PDF metadata is used without parsing the text (crossref is mocked)"""

    BIBTEX = "@article{x,\n author = {One, Author},\n doi = {10.1000/meta},\n title = {From Metadata},\n year = {2025}\n}"

    def test_metadata_doi_skips_text(self):
        from unittest import mock
        from papers.extract import extract_pdf_metadata
        with mock.patch('papers.extract.parse_doi_from_pdf_metadata', return_value='10.1000/meta'), \
             mock.patch('papers.extract.fetch_bibtex_by_doi', return_value=self.BIBTEX) as fetch, \
             mock.patch('papers.extract.pdfhead') as pdfhead:
            bibtex = extract_pdf_metadata('paper.pdf')
        self.assertIn('From Metadata', bibtex)
        fetch.assert_called_once_with('10.1000/meta')
        pdfhead.assert_not_called()

    def test_unregistered_metadata_doi_falls_back_to_text(self):
        from unittest import mock
        from papers.extract import extract_pdf_metadata
        from papers.fetch import DOIRequestError
        def fetch(doi):
            if doi == '10.1000/meta':
                raise DOIRequestError(doi)
            return self.BIBTEX
        with mock.patch('papers.extract.parse_doi_from_pdf_metadata', return_value='10.1000/meta'), \
             mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=fetch), \
             mock.patch('papers.extract.pdfhead', return_value='doi:10.1000/from-text\nFrom Metadata'), \
             mock.patch('papers.extract.pdftail', return_value=''):
            with self.assertLogs('papers', level='WARNING'):
                bibtex = extract_pdf_metadata('paper.pdf', search_fulltext=False)
        self.assertIn('From Metadata', bibtex)


class FakeResponse:
    def __init__(self, status_code=200, json=None, content_type='application/json', text='', url=''):
        self.status_code = status_code
        self._json = json
        self.url = url
        self.headers = {'content-type': content_type}
        self.text = text
        self.ok = status_code < 400

    def json(self):
        if isinstance(self._json, Exception):
            raise self._json
        return self._json

    def raise_for_status(self):
        if not self.ok:
            raise ValueError(f'HTTP {self.status_code}')


class TestDoiRequests(unittest.TestCase):
    """crossref, doi.org and arxiv requests (mocked), and their cache"""

    CROSSREF = {'DOI': '10.1000/x', 'type': 'journal-article', 'title': ['A Title'],
                'author': [{'family': 'One', 'given': 'A.'}], 'container-title': ['J'],
                'issued': {'date-parts': [[2020]]}, 'reference': [{'key': 'r1'}]}
    CSL = {'DOI': '10.5281/zenodo.1', 'type': 'dataset', 'title': 'A Dataset',
           'author': [{'family': 'Two', 'given': 'B.'}], 'issued': {'date-parts': [[2021]]}}

    def setUp(self):
        import tempfile
        import papers.config as pconfig
        self.pconfig = pconfig
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cache_dir = pconfig.CACHE_DIR
        pconfig.CACHE_DIR = self.tmp.name

    def tearDown(self):
        self.pconfig.CACHE_DIR = self.old_cache_dir
        self.tmp.cleanup()

    def _get(self, routes):
        """fake http_get: the first route whose prefix matches the url"""
        calls = []
        def get(url, **kw):
            calls.append(url)
            for prefix, response in routes:
                if url.startswith(prefix):
                    return response
            raise AssertionError('unexpected request: ' + url)
        return get, calls

    def test_crossref_record_without_references_is_cached(self):
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_doi, fetch_doi_metadata
        get, calls = self._get([('https://api.crossref.org/works/10.1000/X', FakeResponse(json={'message': dict(self.CROSSREF)}))])
        with mock.patch('papers.fetch.http_get', get):
            self.assertIn('A Title', fetch_bibtex_by_doi('10.1000/X'))
            self.assertIn('A Title', fetch_bibtex_by_doi('10.1000/x'))  # same cache entry
            self.assertNotIn('reference', fetch_doi_metadata('10.1000/x'))
        self.assertEqual(len(calls), 1)

    def test_doi_case_is_kept_in_all_queries(self):
        # crossref, doi.org and the journal website get the DOI as given
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_doi
        get, calls = self._get([('https://api.crossref.org/', FakeResponse(404)),
                                ('https://doi.org/', FakeResponse(200, content_type='text/html'))])
        website = mock.Mock(return_value='@article{x, title = {From Website}}')
        with mock.patch('papers.fetch.http_get', get), \
             mock.patch('papers.fetch.fetch_bibtex_on_journal_website', website):
            fetch_bibtex_by_doi('10.1000/NEW')
        self.assertEqual(calls, ['https://api.crossref.org/works/10.1000/NEW', 'https://doi.org/10.1000/NEW'])
        self.assertEqual(website.call_args.args[0], '10.1000/NEW')

    def test_doi_org_for_dois_unknown_to_crossref(self):
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_doi
        get, calls = self._get([('https://api.crossref.org/', FakeResponse(404)),
                                ('https://doi.org/10.5281/zenodo.1', FakeResponse(json=dict(self.CSL)))])
        with mock.patch('papers.fetch.http_get', get):
            bibtex = fetch_bibtex_by_doi('10.5281/zenodo.1')
        self.assertIn('A Dataset', bibtex)
        self.assertIn('Two', bibtex)

    def test_unknown_doi_is_not_searched_on_websites_and_remembered(self):
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_doi, DOINotFoundError
        get, calls = self._get([('https://api.crossref.org/', FakeResponse(404)),
                                ('https://doi.org/', FakeResponse(404, content_type='text/html'))])
        with mock.patch('papers.fetch.http_get', get), \
             mock.patch('papers.fetch.fetch_bibtex_on_journal_website') as website:
            for _ in range(2):
                with self.assertRaises(DOINotFoundError):
                    fetch_bibtex_by_doi('10.1000/misread')
        website.assert_not_called()
        self.assertEqual(len(calls), 2)  # crossref + doi.org, once

    def test_invalid_json_on_doi_org_tries_the_website(self):
        import json
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_doi
        get, calls = self._get([('https://api.crossref.org/', FakeResponse(404)),
                                ('https://doi.org/', FakeResponse(json=json.JSONDecodeError('Expecting value', '<html>', 0)))])
        website = mock.Mock(return_value='@article{x, title = {From Website}}')
        with mock.patch('papers.fetch.http_get', get), \
             mock.patch('papers.fetch.fetch_bibtex_on_journal_website', website):
            self.assertIn('From Website', fetch_bibtex_by_doi('10.1000/badjson'))

    def test_website_bibtex_links_are_relative_to_the_page(self):
        # doi.org redirects to the journal page: its relative links are relative to that page
        from unittest import mock
        from papers.fetch import fetch_bibtex_on_journal_website
        bibtex = '@article{x, doi = {10.1000/web}, title = {From Website}}'
        get, calls = self._get([
            ('https://doi.org/', FakeResponse(text='<a href="cite/x.bib">BibTeX</a>', content_type='text/html',
                                              url='https://journal.example.org/articles/x')),
            ('https://journal.example.org/articles/cite/x.bib', FakeResponse(text=bibtex, content_type='text/plain'))])
        with mock.patch('papers.fetch.http_get', get):
            self.assertEqual(fetch_bibtex_on_journal_website('10.1000/web', as_string=True), bibtex)
        self.assertEqual(calls, ['https://doi.org/10.1000/web', 'https://journal.example.org/articles/cite/x.bib'])

    def test_registered_doi_without_metadata_tries_the_website(self):
        # e.g. a new paper: the DOI resolves but the metadata are not out yet
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_doi
        get, calls = self._get([('https://api.crossref.org/', FakeResponse(404)),
                                ('https://doi.org/', FakeResponse(200, content_type='text/html'))])
        website = mock.Mock(return_value='@article{x, title = {From Website}}')
        with mock.patch('papers.fetch.http_get', get), \
             mock.patch('papers.fetch.fetch_bibtex_on_journal_website', website):
            self.assertIn('From Website', fetch_bibtex_by_doi('10.1000/new'))
            fetch_bibtex_by_doi('10.1000/new')
        self.assertEqual(website.call_count, 2)  # not cached: retried

    def test_arxiv_error_is_raised_not_cached(self):
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_arxiv, DOIRequestError
        get, calls = self._get([('https://arxiv.org/', FakeResponse(503))])
        with mock.patch('papers.fetch.http_get', get):
            for _ in range(2):
                with self.assertRaises(DOIRequestError):
                    fetch_bibtex_by_arxiv('2101.00001')
        self.assertEqual(len(calls), 2)

    def test_arxiv_doi_fetched_from_arxiv(self):
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_doi
        for doi in ['10.48550/arXiv.2101.00001', '10.48550/arxiv.2101.00001']:
            with mock.patch('papers.fetch.fetch_bibtex_by_arxiv', return_value='@misc{x}') as arxiv:
                self.assertEqual(fetch_bibtex_by_doi(doi), '@misc{x}')
            arxiv.assert_called_once_with('2101.00001')

    def test_fulltext_query_parameters(self):
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_fulltext_crossref
        params = []
        with mock.patch('papers.fetch.http_get', side_effect=lambda url, **kw: (params.append(kw['params']), FakeResponse(json={'message': {'items': [dict(self.CROSSREF)]}}))[1]):
            bibtex = fetch_bibtex_by_fulltext_crossref('', title='A Title', author=['One', 'Two'])
            fetch_bibtex_by_fulltext_crossref('', title='A Title', author=['One', 'Two'])  # cached
        self.assertIn('A Title', bibtex)
        self.assertEqual(len(params), 1)
        self.assertEqual(params[0]['query.bibliographic'], 'A Title')
        self.assertEqual(params[0]['query.author'], 'One Two')
        self.assertEqual(params[0]['rows'], 5)
        self.assertNotIn('reference', params[0]['select'])

    def _answers(self, *responses):
        """fake http_get: the responses in turn (the last one again), and the urls asked"""
        calls = []
        def get(url, **kw):
            calls.append(url)
            return responses[min(len(calls), len(responses)) - 1]
        return get, calls

    def test_crossref_429_is_asked_again_once(self):
        # formats.md 1.2: after the wait of Retry-After (at most 30 s)
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_fulltext_crossref
        too_many = FakeResponse(429)
        too_many.headers['Retry-After'] = '2'
        get, calls = self._answers(too_many, FakeResponse(json={'message': {'items': [dict(self.CROSSREF)]}}))
        with mock.patch('papers.fetch.http_get', get), mock.patch('papers.fetch.time.sleep') as sleep:
            self.assertIn('A Title', fetch_bibtex_by_fulltext_crossref('', title='A Title'))
        sleep.assert_called_once_with(2)
        self.assertEqual(len(calls), 2)

    def test_crossref_429_twice_is_a_short_error_not_cached(self):
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_fulltext_crossref, RequestFailed
        get, calls = self._answers(FakeResponse(429))
        with mock.patch('papers.fetch.http_get', get), mock.patch('papers.fetch.time.sleep') as sleep:
            for _ in range(2):
                with self.assertRaises(RequestFailed) as error:
                    fetch_bibtex_by_fulltext_crossref('a long query of many words')
                self.assertEqual(str(error.exception), 'crossref: HTTP 429 Too Many Requests')  # no URL
        sleep.assert_called_with(5)  # without Retry-After
        self.assertEqual(len(calls), 4)  # not cached: asked again

    def test_crossref_without_answer_is_a_short_error(self):
        import requests
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_fulltext_crossref, RequestFailed
        timeout = requests.exceptions.ReadTimeout('HTTPSConnectionPool(...): Read timed out. url: /works?query=...')
        with mock.patch('papers.fetch.http_get', side_effect=timeout):
            with self.assertRaisesRegex(RequestFailed, '^crossref: timed out$'):
                fetch_bibtex_by_fulltext_crossref('a long query of many words')

    def test_doi_429_is_a_request_failure(self):
        # crossref did not answer, doi.org has no metadata: the error of crossref
        from unittest import mock
        from papers.fetch import fetch_bibtex_by_doi, RequestFailed
        get, calls = self._get([('https://api.crossref.org/', FakeResponse(429)),
                                ('https://doi.org/', FakeResponse(503, content_type='text/html'))])
        with mock.patch('papers.fetch.http_get', get), mock.patch('papers.fetch.time.sleep'), \
                mock.patch('papers.fetch.fetch_bibtex_on_journal_website', side_effect=ValueError('no link')):
            with self.assertRaises(RequestFailed) as error:
                fetch_bibtex_by_doi('10.1000/x')
        self.assertEqual(str(error.exception), '10.1000/x: crossref: HTTP 429 Too Many Requests')
        self.assertEqual(calls, ['https://api.crossref.org/works/10.1000/x'] * 2 + ['https://doi.org/10.1000/x'])


class TestRequestFailedMessage(unittest.TestCase):
    """formats.md 1.2: when a request failed, the error of the metadata of a PDF says so"""

    TEXT = 'A Title Of Some Length about something\n\nSome One, Other Two\n\nhttps://doi.org/10.1000/x and more words here'

    def failure(self):
        from papers.fetch import RequestFailed
        return RequestFailed('crossref', 'HTTP 429 Too Many Requests', 429)

    def test_fulltext_query(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        with mock.patch('papers.extract.fetch_bibtex_by_fulltext_crossref', side_effect=self.failure()), \
                self.assertLogs('papers', 'WARNING') as logs:
            with self.assertRaisesRegex(ValueError, r'^failed to extract metadata: crossref did not answer '
                                        r'\(HTTP 429 Too Many Requests\): try again later$'):
                extract_txt_metadata(self.TEXT, search_doi=False, search_fulltext=True)
        self.assertIn('fulltext query failed: crossref: HTTP 429 Too Many Requests', logs.output[0])

    def test_doi_candidate(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=self.failure()), \
                self.assertLogs('papers', 'WARNING'):
            with self.assertRaisesRegex(ValueError, 'crossref did not answer'):
                extract_txt_metadata(self.TEXT, search_doi=True, search_fulltext=False)

    def test_doi_of_the_pdf_metadata(self):
        from unittest import mock
        from papers.extract import _metadata_from_pdf_contents
        with mock.patch('papers.extract.fetch_bibtex_by_doi', side_effect=self.failure()), \
                self.assertLogs('papers', 'WARNING'):
            with self.assertRaisesRegex(ValueError, 'crossref did not answer'):
                _metadata_from_pdf_contents('10.1000/x', lambda: ('no doi in this text at all', '', ''),
                                            search_doi=True, search_fulltext=False)

    def test_nothing_matched(self):
        from unittest import mock
        from papers.extract import extract_txt_metadata
        with mock.patch('papers.extract.fetch_bibtex_by_fulltext_crossref', return_value='@article{x, title = {Another Paper Altogether}}'), \
                self.assertLogs('papers', 'WARNING'):
            with self.assertRaisesRegex(ValueError, 'pass the DOI with --doi'):
                extract_txt_metadata(self.TEXT, search_doi=False, search_fulltext=True)


class TestPrefetch(unittest.TestCase):

    def test_prefetch_runs_each_pdf_and_restores_logging(self):
        from unittest import mock
        from papers import logger
        from papers.extract import prefetch_pdf_metadata
        seen = []
        def network(metadata_doi, read_text, *a, **kw):
            seen.append((metadata_doi, read_text()))
            logger.warning('silenced')
            raise ValueError('errors are left to the second pass')
        level = logger.level
        with mock.patch('papers.extract.parse_doi_from_pdf_metadata', side_effect=lambda pdf: '10.1/meta' if pdf == 'a.pdf' else None), \
             mock.patch('papers.extract.pdfhead', side_effect=lambda pdf: 'head ' + pdf), \
             mock.patch('papers.extract.pdftail', return_value='tail'), \
             mock.patch('papers.extract.pdf_info_text', return_value='info'), \
             mock.patch('papers.extract._metadata_from_pdf_contents', side_effect=network):
            prefetch_pdf_metadata(['a.pdf', 'b.pdf', 'c.pdf'])
        self.assertEqual(sorted(seen, key=str), sorted([('10.1/meta', ('', '', '')), (None, ('head b.pdf', 'tail', 'info')), (None, ('head c.pdf', 'tail', 'info'))], key=str))
        self.assertEqual(logger.level, level)


class TestDamagedXmp(unittest.TestCase):

    def test_damaged_xmp_is_no_metadata(self):
        # a PDF whose XMP reference is not a stream (pymupdf: "code=7: object is not a stream")
        from papers.extract import parse_doi_from_pdf_metadata_pymupdf
        doc = mock.MagicMock()
        doc.__enter__.return_value = doc
        doc.metadata = {'title': 'Modern Analogues of Late-Quaternary Pollen Spectra'}
        doc.get_xml_metadata.side_effect = RuntimeError('code=7: object is not a stream')
        with mock.patch('pymupdf.open', return_value=doc):
            self.assertIsNone(parse_doi_from_pdf_metadata_pymupdf('x.pdf'))


class TestUnreadableText(unittest.TestCase):

    def test_control_characters_read_with_pdftotext(self):
        # PyMuPDF on PDFs whose fonts have no Unicode map: glyph numbers
        import papers.extract as extract
        garbled = '\x01\x02\x03\x04\x05\x06\x03\x02 \x05\x07 \x08\t\x02 \x04\x02\n' * 20
        self.assertTrue(extract._unreadable(garbled))
        self.assertFalse(extract._unreadable('Response of the pelagic environment\x0c' * 20))
        self.assertFalse(extract._unreadable(''))
        with mock.patch('os.path.isfile', return_value=True), \
                mock.patch.object(extract, 'readpdf_pymupdf', return_value=garbled), \
                mock.patch.object(extract, 'readpdf_poputils', return_value='Response of the pelagic') as poppler:
            with mock.patch('shutil.which', return_value='/usr/bin/pdftotext'):
                self.assertEqual(extract.readpdf('x.pdf'), 'Response of the pelagic')
            with mock.patch('shutil.which', return_value=None):
                self.assertEqual(extract.readpdf('x.pdf'), garbled)
            self.assertEqual(poppler.call_count, 1)

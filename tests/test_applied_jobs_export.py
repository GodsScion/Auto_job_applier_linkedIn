'''Tests for the CSV download of the applied jobs history.'''
import csv
import io

import pytest

import app as panel

COLUMNS = ['Job ID', 'Title', 'Company', 'HR Name', 'HR Link', 'Job Link', 'External Job link', 'Date Applied']


@pytest.fixture
def history(tmp_path, monkeypatch):
    '''Points the app at an empty folder and returns a function that writes the history file.'''
    monkeypatch.setattr(panel, 'PATH', str(tmp_path))

    def write(*rows: dict) -> None:
        with open(tmp_path / 'all_applied_applications_history.csv', 'w', newline='', encoding='utf-8') as file:
            writer = csv.DictWriter(file, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
    return write


def download() -> tuple:
    '''Returns the response and the rows of the downloaded file.'''
    response = panel.app.test_client().get('/applied-jobs/export')
    return response, list(csv.DictReader(io.StringIO(response.data.decode('utf-8-sig'))))


def test_applied_jobs_are_exported(history):
    history({'Job ID': '1', 'Title': 'Engineer, Backend', 'Company': 'Société "Nord"',
             'Job Link': 'https://www.linkedin.com/jobs/view/1', 'Date Applied': '2026-09-05 10:11:12.345678'})
    response, rows = download()
    assert response.status_code == 200
    assert response.headers['Content-Disposition'] == 'attachment; filename="applied_jobs.csv"'
    assert rows == [{'company': 'Société "Nord"', 'role': 'Engineer, Backend', 'status': 'Applied',
                     'appliedAt': '2026-09-05', 'platform': 'LinkedIn', 'url': 'https://www.linkedin.com/jobs/view/1'}]


def test_pending_jobs_are_left_out(history):
    history({'Title': 'A', 'Company': 'One', 'Date Applied': 'Pending'},
            {'Title': 'B', 'Company': 'Two', 'Date Applied': ''},
            {'Title': 'C', 'Company': 'Three', 'Date Applied': '2026-09-05 10:11:12'})
    assert [row['role'] for row in download()[1]] == ['C']


@pytest.mark.parametrize('text', ['=1+1', '+1', '-1', '@SUM(A1)'])
def test_a_title_is_never_a_formula(history, text):
    history({'Title': text, 'Company': 'Line\nbreak', 'Date Applied': '2026-09-05'})
    row = download()[1][0]
    assert (row['role'], row['company']) == ("'" + text, 'Line break')


def test_missing_history_is_a_404(history):
    response = panel.app.test_client().get('/applied-jobs/export')
    assert response.status_code == 404

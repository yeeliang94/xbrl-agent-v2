"""The sentence the Activity tab shows when the mTool workbook is filled."""
from app.filing.job import _done_message


def test_counts_are_written_as_words_a_person_reads():
    one = _done_message({"written": 1, "not_written": 0, "notes": 1, "reports": 1})
    assert one == "The mTool workbook is filled: 1 figure written, 0 not written, 1 note and 1 report field written."
    many = _done_message({"written": 214, "not_written": 2, "notes": 11})
    assert many == "The mTool workbook is filled: 214 figures written, 2 not written, 11 notes and 0 report fields written."

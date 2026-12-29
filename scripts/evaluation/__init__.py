"""The evaluation kit: how well the app does on filings people have already filed.

`scripts/evaluate.py` is the command. docs/evaluation-guide.md says how to use
it and docs/evaluation-plan.md why it works this way. It lives in scripts/,
not app/, because only an evaluation uses it and app/ ships to Azure.

- `cases`: one folder per filing, outside the repository.
- `reference`: what a filled mTool workbook says, read without any run.
- `pdf_text`: the words of a report's own text, when it has any.
- `build`: turns PDFs and workbooks in the inbox into cases.
- `figures`, `text_match`, `notes`: the scoring. No AI is asked for a score.
- `settle`: a person's answers where the app and the workbook disagree.
- `rounds`, `compare`, `report`: run, score, compare two rounds, write it up.
"""

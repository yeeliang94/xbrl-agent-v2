# Checking the company AI gateway

Do this on your company Windows machine before pull request 13 is merged. It shows whether the updated AI libraries work
with the company's AI service. The first check sends only made-up words, never a document.

## 1. Get the new version

Close the app if it is running. Open Command Prompt in the app's folder and run these one at a time:

```bat
git fetch
git switch security-hardening
git pull
start.bat
```

If git asks you to sign in, use your GitHub account: the repository is now private. If `git switch` says you have local
changes, stop and send me the message.

`start.bat` installs the updated libraries, so this start is slower than usual. A few seconds after it says "Starting the server...", open
http://localhost:8100 in your browser and sign in to check it works. Then go back to Command Prompt and close the app: press **Ctrl+C**, and type
**Y** if it asks.

## 2. Run the check

```bat
venv\Scripts\python.exe scripts\check_gateway.py
```

It ends with a summary and a **Result** line, which must say **PASS**. It says PASS only when these five lines say **works**:

- GPT call
- GPT call with app settings
- Claude call
- GPT answer sent back
- Claude answer sent back

The two "answer sent back" lines are the ones I could not test from the Mac. The cache line may say "refused: the app drops it
and carries on". The two sandbox lines do not decide this check.

Copy everything it printed and send it to me, even if it all works. Read it first: a FAIL line quotes the gateway's own error
message. The script hides your key and the gateway's address, but take out anything else you would not share.

If your gateway uses other model names, add them:

```bat
venv\Scripts\python.exe scripts\check_gateway.py --gpt-model NAME --claude-model NAME
```

## 3. Try one real filing

Run `start.bat` again. Upload one report you may use for testing, and let it finish. Check three things:

- the run finishes without an error
- the figures and notes appear for review
- the filled workbook downloads and opens in mTool

## 4. Go back if something fails

Close the app first (**Ctrl+C**, then **Y** if it asks), or Windows may not let the libraries be replaced. Then:

```bat
git switch main
git pull
start.bat
```

This puts the earlier libraries back. Your runs and accounts stay as they are.

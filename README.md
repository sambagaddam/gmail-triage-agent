# Gmail triage agent

Checks your Gmail inbox every morning at 8:00 and shows a private dashboard on your own computer.
Each email gets an importance (high, medium, low), a category, a one-line note and a suggested action:

| Action | Meaning |
|---|---|
| Reply | Someone is waiting for an answer from you |
| Review | You need to pay, sign, confirm or read something |
| Keep | Nothing to do, but worth having later |
| Delete | No lasting value |

The agent only suggests. Its Gmail permission is read-only, so it cannot send, change or delete mail.
Emails you answer, archive or delete in Gmail leave the dashboard at the next check.

Try the dashboard with made-up emails after step 1:

```powershell
.venv\Scripts\python -m gmail_triage demo
```

## Setup (Windows)

This is the short version. The [runbook](RUNBOOK.md) covers every input, daily use and troubleshooting.

### 1. Install

Needs Python 3.10.7 or later. In this folder:

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

### 2. Connect Gmail

Google requires your own (free) client file for this:

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project and
   [enable the Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com).
2. Open **Google Auth platform** and click **Get started**. Choose audience **External**.
3. Under **Audience**, add your address as a test user. While the app is in "Testing", Google ends your
   sign-in every 7 days; **Publish app** removes that limit.
4. Under **Clients**, create a client of type **Desktop app** and download its JSON file.
5. Keep the file outside this repository, for example in `%LOCALAPPDATA%\gmail-triage-agent\credentials.json`
   (create the folder if needed).
6. Sign in:

```powershell
.venv\Scripts\python -m gmail_triage login --account you@gmail.com --credentials "$env:LOCALAPPDATA\gmail-triage-agent\credentials.json"
```

Your password is only ever typed on Google's own page. `--credentials` can be left out if the file is in
the place shown above.

Google warns that the app is unverified, because it is your own private app. Check that it is the
project you just made, then use **Advanced** to continue.

### 3. Connect Claude

Use one of these. Both bill a [Claude Console](https://platform.claude.com/) account.

- Install the [`ant` CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart) and run `ant auth login`.
- Or create an API key and save it as a Windows user environment variable named `ANTHROPIC_API_KEY`,
  then open a new terminal.

### 4. Run

```powershell
.venv\Scripts\python -m gmail_triage serve --account you@gmail.com
```

The dashboard opens at http://127.0.0.1:8765. To start it in the background whenever you sign in to Windows:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_startup.ps1 -Account you@gmail.com
```

`scripts\uninstall_startup.ps1` undoes that. The daily check needs the computer to be awake; a missed
one runs soon after it wakes.

## Settings

Set these as environment variables. All are optional.

| Name | Default | Purpose |
|---|---|---|
| `TRIAGE_DAILY_AT` | `08:00` | Time of the daily check, 24-hour clock |
| `TRIAGE_GMAIL_QUERY` | `in:inbox newer_than:3d` | Which mail to look at (Gmail search syntax) |
| `TRIAGE_MAX_PER_SCAN` | `250` | Most emails sent to Claude in one check; the rest wait |
| `TRIAGE_MODEL` | `claude-opus-5-6` | Claude model. `claude-haiku-5-5` costs much less and may judge less well |
| `TRIAGE_KEEP_DAYS` | `14` | How long results are kept |
| `TRIAGE_PORT` | `8765` | Dashboard port |
| `TRIAGE_DATA_DIR` | `%LOCALAPPDATA%\gmail-triage-agent` | Where private files live |

## Privacy

- No account details are in this repository. The Gmail address is given on the command line each time.
- The sender, recipients, subject and up to 6,000 characters of text of each new email are sent to the
  Claude API. Attachments are not. Claude Opus 5.6 requires 30-day data retention.
- Senders, subjects and notes are stored in the data folder above, outside this repository. Email text is not stored.
- `token.json` in that folder gives read access to your mail. Don't share it. You can revoke it at
  https://myaccount.google.com/connections.
- The dashboard only answers to this computer.

## Tests

```powershell
.venv\Scripts\python -m unittest discover -s tests
```

Problems are shown on the dashboard, with details in `agent.log` in the data folder.

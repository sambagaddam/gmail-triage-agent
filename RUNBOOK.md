# Runbook: Gmail triage agent

How to collect what the agent needs, set it up on a Windows computer, run it every day and fix it when it
stops. Run every command in PowerShell, from the project folder unless a step says otherwise.

Replace `YOUR_GMAIL_ADDRESS` with the Gmail address you want watched. Never put the address, the Google file
or any key into a file in this folder: the repository is meant to hold code only.

## 1. What you need

| Input | What it is for | Where you get it | Where it is kept |
|---|---|---|---|
| Gmail address | The inbox to watch | You have it | Startup shortcut on your computer |
| Google client file (`credentials.json`) | Lets the agent ask Google for access | Google Cloud, [section 3](#3-get-the-google-client-file) | Data folder |
| Gmail approval (`token.json`) | Read-only access to your mail | Made when you sign in, [section 4](#4-connect-gmail) | Data folder |
| Claude sign-in or API key | Rates the emails | Claude Console, [section 5](#5-connect-claude) | Your Windows profile |
| Claude credits | Pays for the ratings | Claude Console billing | Your Console account |

The data folder is `%LOCALAPPDATA%\gmail-triage-agent`, outside the project. The agent never asks for your
Gmail password. You only type that on Google's own page.

You also need Windows 10 or 11, [Python](https://www.python.org/downloads/) 3.10.7 or later and
[Git](https://git-scm.com/downloads). Check them with:

```powershell
py --version
git --version
```

## 2. Install the agent

1. Download the code, in the folder where you keep projects:

   ```powershell
   git clone https://github.com/sambagaddam/gmail-triage-agent.git
   cd gmail-triage-agent
   ```

2. Install what it needs:

   ```powershell
   py -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

3. Create the data folder:

   ```powershell
   mkdir "$env:LOCALAPPDATA\gmail-triage-agent" -Force
   ```

4. Check the install with made-up emails. A dashboard should open. Press Ctrl+C to stop it.

   ```powershell
   .venv\Scripts\python -m gmail_triage demo
   ```

## 3. Get the Google client file

This is free. Ignore any offer to upgrade, start a trial or add a card. Google renames its pages from time to
time, so a label may differ slightly.

1. **Create a project.** Open [New Project](https://console.cloud.google.com/projectcreate), signed in with the
   Gmail account to watch. Enter a name, leave the parent as **No organization** and click **Create**.
2. **Turn on the Gmail API.** Open the [Gmail API page](https://console.cloud.google.com/apis/library/gmail.googleapis.com).
   Check that your new project is named at the top, then click **Enable**.
3. **Set up the consent screen.** Open [Google Auth Platform](https://console.cloud.google.com/auth/overview) and
   click **Get started**.
   - App name: anything you will recognize later.
   - User support email: your address.
   - Audience: **External**.
   - Contact information: your address.
   - Accept the policy if you agree, click **Continue**, then **Create**. Nothing is saved until you click **Create**.
4. **Add yourself as a test user.** Open [Audience](https://console.cloud.google.com/auth/audience). Under
   **Test users**, click **Add users**, type your address, press Enter and click **Save**. Reload the page and
   check that your address is listed.
5. **Create the client.** Open [Clients](https://console.cloud.google.com/auth/clients) and click **Create client**.
   Choose **Desktop app**, click **Create**, and download the JSON file straight away.
6. **Move the file** out of Downloads into the data folder:

   ```powershell
   Move-Item "$HOME\Downloads\client_secret_*.json" "$env:LOCALAPPDATA\gmail-triage-agent\credentials.json"
   ```

   If this reports that the file already exists, more than one file matched. Move the newest one by hand.

**Testing or published?** While the publishing status is **Testing**, Google ends the sign-in every 7 days and you
repeat section 4. **Publish app** on the Audience page removes that limit. If the button is greyed out, Google
wants more details on the Branding page first. The agent works either way.

## 4. Connect Gmail

1. Start the sign-in:

   ```powershell
   .venv\Scripts\python -m gmail_triage login --account YOUR_GMAIL_ADDRESS
   ```

   If the Google file is somewhere else, add `--credentials "C:\path\to\file.json"`.

2. In the browser, choose the same account.
3. Google warns that it hasn't verified the app, because it is your own. Check that the name is the one you chose,
   then continue. The link may be under **Advanced**.
4. Allow it to **view** your email. Stop if it asks to send or delete email: this agent never does.
5. The terminal should say `Connected` and your address.

## 5. Connect Claude

You need a [Claude Console](https://platform.claude.com/) account, which is separate from claude.ai.

1. **Sign in, in one of two ways.**
   - **With the `ant` tool (no key to look after).** Download the Windows zip from its
     [releases page](https://github.com/anthropics/anthropic-cli/releases) (`windows_amd64` for most computers),
     unzip it, open PowerShell in that folder and run:

     ```powershell
     .\ant auth login
     ```

     Approve in the browser and wait until the terminal says `Logged in`.

   - **With an API key.** Create one in the Console. In Windows, search for "Edit environment variables for your
     account", add a new user variable named `ANTHROPIC_API_KEY` and paste the key as its value.

2. **Add credits** on the Console [billing page](https://platform.claude.com/settings/billing), for the same
   organization you signed in to. Check whether auto-reload is on before you pay.

3. **Choose the model.** The default, Claude Opus 5.6, judges best. Claude Haiku 5.5 costs far less. To use Haiku:

   ```powershell
   [Environment]::SetEnvironmentVariable('TRIAGE_MODEL', 'claude-haiku-5-5', 'User')
   ```

   Rough estimate for 75 emails a day: under $1 a month with Haiku, $20 to $25 with Opus.

4. **Open a new PowerShell window** in the project folder, so it picks up these settings.

## 6. First check

```powershell
.venv\Scripts\python -m gmail_triage scan --account YOUR_GMAIL_ADDRESS
```

It should end with a line like `Scan done: 50 new, 0 failed, 0 waiting`. If not, see
[section 9](#9-when-something-goes-wrong).

## 7. Start it with Windows

1. Install the startup shortcut. No administrator rights are needed.

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install_startup.ps1 -Account YOUR_GMAIL_ADDRESS
   ```

2. Start it now, without waiting for the next sign-in:

   ```powershell
   Invoke-Item "$([Environment]::GetFolderPath('Startup'))\Gmail Triage Agent.lnk"
   ```

3. After about 20 seconds, open http://127.0.0.1:8765 and bookmark it. No window opens on its own.

## 8. Everyday use

- The agent checks at 8:00 every morning. If the computer was off or asleep, it checks soon after it is next in use.
- Work from the top: high importance first. **Open in Gmail** opens the email. **Done** removes it from the
  dashboard and changes nothing in Gmail.
- Emails you answer, archive or delete in Gmail leave the dashboard at the next check.
- **Check now** updates the dashboard at any time.
- Skim the **Delete** list before you delete. The ratings are suggestions and can be wrong.

**Weekly, while the Google app is in Testing:** when the dashboard says the Gmail sign-in has expired, run the
command in section 4 again, then click **Check now**.

**Change the time**, for example to 7:30, then restart the agent:

```powershell
[Environment]::SetEnvironmentVariable('TRIAGE_DAILY_AT', '07:30', 'User')
```

**Stop the agent:**

```powershell
Get-CimInstance Win32_Process -Filter "name='pythonw.exe'" | Where-Object { $_.CommandLine -match 'gmail_triage serve' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
```

**Restart it:** stop it, open a new PowerShell window, then run step 2 of section 7.

**Update to the newest code:** stop the agent, run these, then start it again.

```powershell
git pull
.venv\Scripts\python -m pip install -r requirements.txt
```

All settings are listed in the [README](README.md#settings).

## 9. When something goes wrong

The dashboard shows the problem at the top. Details are in the log:

```powershell
Get-Content "$env:LOCALAPPDATA\gmail-triage-agent\agent.log" -Tail 30
```

| What you see | What to do |
|---|---|
| The dashboard page doesn't open | The agent isn't running. Start it (section 7, step 2) |
| "The agent is not running" on an open page | The same. The page reconnects by itself |
| Gmail is not connected yet, or the sign-in has expired | Sign in again (section 4) |
| Google says "Access blocked" | Add your address as a test user (section 3, step 4) |
| Google client file not found | Check the file's place and name (section 3, step 6) |
| The saved sign-in is for a different account | Run section 4 with the right address |
| "This dashboard holds mail for" another address | Sign in with the first account, or set `TRIAGE_DATA_DIR` to a new folder |
| Claude is not connected yet | Do section 5, step 1, then restart the agent |
| Claude Console account is out of credits | Add credits (section 5, step 2), then click **Check now** |
| Some emails could not be judged | Click **Check now**. If it keeps happening, read the log |
| Port is not available, in the log | The agent is already running. Open the dashboard |
| `--account` is required | Add `--account YOUR_GMAIL_ADDRESS` to the command |

If the agent couldn't check for more than 3 days, older emails are skipped. To catch up once, stop the agent, run
these in one window, then start it again:

```powershell
$env:TRIAGE_GMAIL_QUERY = 'in:inbox newer_than:10d'
.venv\Scripts\python -m gmail_triage scan --account YOUR_GMAIL_ADDRESS
```

## 10. Remove it

1. Stop the agent (section 8).
2. Remove the startup shortcut:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\uninstall_startup.ps1
   ```

3. Remove its access to Gmail at https://myaccount.google.com/connections.
4. Delete the data folder, which holds the sign-in files and results. This can't be undone.
   Open it with `explorer "$env:LOCALAPPDATA\gmail-triage-agent"`, check what is in it and delete it.
5. If you made an API key only for this, delete it in the Claude Console.

## Before you commit changes

- Keep `credentials.json`, `token.json`, keys and your address out of this folder.
- Git stamps your email address on every commit. To hide it, copy the no-reply address from your
  [GitHub email settings](https://github.com/settings/emails) and set it for this project:

  ```powershell
  git config user.email "YOUR_GITHUB_NOREPLY_ADDRESS"
  ```

- Search your staged changes. This should print nothing:

  ```powershell
  git diff --cached | Select-String 'YOUR_GMAIL_ADDRESS', 'client_secret"', 'refresh_token"', 'sk-ant-'
  ```

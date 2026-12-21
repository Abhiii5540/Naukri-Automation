# Naukri Automation

**Naukri Automation finds matching jobs, applies on your behalf and shows you what still needs your attention.** It runs on your Windows PC using Python, Playwright and Chrome.

After a successful preview, you can run it once or schedule it for **8 AM IST**. If your PC is off at 8, the app can catch up later that day when you're signed in and online.

## What happens during a live run

1. **Résumé refresh.** The app checks your profile and application history. If you're below your daily limit, it re-uploads your approved PDF and verifies the upload.
2. **Job search.** It checks recommendations first, then searches by keyword if needed. Jobs posted in the last 72 hours get priority.
3. **Matching.** It filters by role, skills, experience and salary. Preferred locations rank higher, and jobs with undisclosed pay can still qualify.
4. **Applications.** It skips known duplicates, prioritizes different employers and uses your saved answers for supported recruiter questions. The default limits are five applications per day and one per employer. You can adjust both.
5. **Daily report.** Open the dashboard from the Windows notification to see what was confirmed or skipped and why. A checklist flags jobs on employer websites, unanswered questions and uncertain submissions.

> [!IMPORTANT]
> **Demo** uses fictional jobs. **Preview** checks real listings without uploading your résumé or applying. **Live mode** can submit applications and screening answers without asking you about each job.
>
> This independent project has no affiliation with Naukri. Check the platform's current terms and use automation only where permitted.

[Try the offline demo](#try-the-offline-demo) · [Set up your account](#set-up-your-account) · [Customize matching](#customize-matching) · [Schedule a run](#schedule-a-run) · [Read the results](#read-the-results) · [Troubleshooting](#troubleshooting) · [Contribute](CONTRIBUTING.md)

![Offline demo dashboard showing five confirmed applications at five employers, history verification and three daily reports](docs/report.png)

*In this fictional demo, 24 listings led to five confirmed applications at five employers. Three jobs required a visit to the employer’s website and one had an unanswered interview question.*

## Try the offline demo

You only need [Python 3.11 or newer](https://www.python.org/downloads/windows/) for the demo. No Naukri account, résumé, browser automation or installed packages are required.

1. [Download the ZIP](https://github.com/Abhiii5540/Naukri-Automation/archive/refs/heads/main.zip), right-click it and choose **Extract All**. Alternatively, use Git in PowerShell.

   ```powershell
   git clone https://github.com/Abhiii5540/Naukri-Automation.git
   cd Naukri-Automation
   ```

2. Open the extracted folder that contains `README.md`. Double-click **Demo.cmd**. The demo opens `demo-reports/daily.html` in your browser.
3. Click **Filter breakdown** to see why 24 listings produced five confirmations. Open **Full run report** to inspect individual outcomes. Try the CSV links or open `demo-reports/manual-review.txt`.

If you prefer a terminal, run these commands from the project folder.

```powershell
py -3 -m naukri.demo
Start-Process .\demo-reports\daily.html
```

![Offline report showing how experience, role, pay and employer websites affected matches in each recommendation tab and keyword searches](docs/filters.png)

## Set up your account

### 1. Prepare your PC

- Use Windows 10 or 11, [Google Chrome](https://www.google.com/chrome/) and Python 3.11 or newer. Check with `py -3 --version` or `python --version`. The scripts use the installed Chrome browser.
- Keep the extracted project in a permanent, writable local folder such as `C:\Projects\Naukri-Automation`. Avoid shared or cloud-synced folders. Use one installation per account.
- Have your Naukri profile name and the **same PDF already attached to your profile** ready. The filename must match exactly. A simple filename like `Resume.pdf` works best.
- Use **India Standard Time** for scheduling. The app targets jobs in India, including remote roles. It runs locally with your signed-in Windows account. No Codex, API key or cloud account is required.

### 2. Run the setup wizard

Double-click **Setup.cmd**. It creates `.venv`, installs [Playwright](requirements.txt), and asks for your preferences. Internet access is needed for the package installation. You can paste a quoted PDF path or drag the file into the window.

| Wizard question | Fictional example | How the app uses it |
| --- | --- | --- |
| Profile name | Example Candidate | Checks the signed-in account |
| Attached PDF | `C:\CV\Resume.pdf` | Copies it locally and records its SHA-256 fingerprint |
| Actual experience | `2.5` | Matches experience ranges and answers total-experience questions |
| Minimum annual pay | `12` | Accepts a pay ceiling of ₹12 lakh per year or higher |
| Preferred cities | `Pune, Bengaluru, Remote` | Ranks matching locations higher while keeping India-wide results |
| Daily limit | `5` | Reserves at most five slots, including applications already seen today |
| Roles per employer | `1` | Prioritizes different companies |
| Custom job titles | Press Enter | Uses the built-in Java and backend rules |

Type **YES** to save. The wizard creates `config.toml` and `private/approved.pdf`. It leaves your original PDF in place. The app checks the local fingerprint before using the copy. It can verify the filename visible on Naukri, so make sure the contents match too.

**Setup does not schedule anything.** Review the generated `config.toml`. Keep your own changes there. The tracked [config.example.toml](config.example.toml) is a fictional example for the tests, with wider experience bands and a higher limit than the wizard defaults.

### 3. Choose what recruiters can receive

Setup supplies **your actual total experience** even if you skip this step. To answer additional prompts, copy the [commented template](screening.example.toml) once, then edit your private copy.

```powershell
Copy-Item .\screening.example.toml .\private\screening.toml -Confirm
notepad .\private\screening.toml
```

Replace sample values with accurate details. Remove the leading `#` only for answers you want to share with matching recruiters. A value of `false` sends “No”. Leave unanswered fields commented out. Put general settings above any table headings.

```toml
official_notice_days = 45
serving_notice = false
expected_lpa = 16
current_city = "Jaipur"

[skill_years]
Java = 2.5
SQL = 2
```

The minimum salary filter and the expected salary response are separate. Listing a skill for ranking never sets years of experience in that skill. Unrecognized questions and unsupported forms go to manual review. Check the report and Naukri history before trying an unfinished job again.

### 4. Sign in and preview

1. Double-click **Sign-in.cmd**. In the new Chrome window, enter your credentials and any OTP directly on Naukri. Never put them into a configuration file.
2. Leave the window and its tabs open. The app checks the profile, saves the session locally and inspects listings. A preview may take up to 40 minutes. It does not upload a résumé or click Apply.
3. Open `Reports\preview.html`. Check the companies, jobs, pay and reasons for review. If anything looks wrong, edit your settings and run **Sign-in.cmd** again. It reuses your session.
4. A successful preview is required before live use. Changes to settings, the approved PDF or screening answers require a new preview. To replace the saved login, run **Renew-login.cmd**.

## Customize matching

**Built-in mode** covers Java, Spring, Hibernate and J2EE development, full-stack roles including React and Node.js, and relevant technical consulting. Software and backend jobs can also qualify through terms such as Kafka, microservices or API. Training, testing and unrelated roles have exclusions. Review examples in [matching.py](naukri/matching.py).

**Custom mode** lets you choose another role family. For example, enter `Data Analyst, BI Analyst` in the wizard and `SQL, Power BI` at the skills prompt. This replaces the built-in role checks. A title must contain at least one title phrase. If skills are specified, at least one must appear in the title, skills or description. Excluded title terms take precedence. Matching is case-insensitive and uses literal words and phrases, so include variants when needed.

To edit manually, replace the relevant keys in the existing sections of `config.toml`. Avoid duplicating section headings or keys.

```toml
[filters]
custom_titles = ["Data Analyst", "BI Analyst"]
custom_skills = ["SQL", "Power BI"]
exclude_titles = ["Intern", "Trainee", "Manager"]
preferred_skills = ["SQL", "Power BI", "Excel"]

[run]
queries = ["Data Analyst", "BI Analyst"]
additional_queries = []
priority_queries = ["Data Analyst", "BI Analyst"]
salary_queries = []
max_submissions = 5
max_per_employer = 1
```

**Search terms discover jobs. Filters decide eligibility.** A few examples for someone with 2.5 years of experience and a ₹12 LPA minimum follow.

| Listing | Outcome if other checks pass |
| --- | --- |
| Data Analyst, SQL, 2–4 years, ₹8–14 LPA | Eligible because the upper end reaches ₹12 LPA |
| BI Analyst, Power BI, 2–3 years, undisclosed pay | Eligible. Confirm compensation with the recruiter |
| Data Analyst, SQL, ₹8–11 LPA | Skipped because the ceiling is below ₹12 LPA |
| Data Analyst, SQL, 4–6 years | Skipped under the wizard's default experience rule |
| Data Analyst Intern, SQL | Skipped by the title exclusion |
| Matching job with a company-site Apply button | Listed for you to complete manually |

The wizard uses your actual experience by default. You can broaden discovery deliberately. Setting `range_years = [3, 4]` accepts ranges containing either of those years in addition to your actual experience. Setting `allow_exact_years = [3, 4, 5]` adds those exact advertised numbers. Neither setting changes your screening answer. The matching rules are keyword-based and can miss context, including negation in custom mode.

## Schedule a run

> [!WARNING]
> Installing the task enables real applications. It can start later **today** if the time is already past 8 AM IST. Start with a small limit. Leave the task uninstalled if you only want previews.

Open PowerShell in the project folder. After a successful preview, use the following commands.

```powershell
.\Windows-task.ps1 -Mode Install
.\Windows-task.ps1 -Mode Status
.\Windows-task.ps1 -Mode TestGuard
```

Look for **Naukri Morning** in Windows Task Scheduler. Status shows whether the task is enabled and the next trigger. TestGuard checks the installation and timing without applying.

- At **8 AM IST**, Windows tries to start the worker. After a missed start it checks again at sign-in, unlock or wake and every 15 minutes until midnight. The PC must be on, online and signed in. The task cannot turn on your laptop. Each live run has up to four hours and ends by midnight.
- Before applying, the worker checks your account and prior submissions, re-uploads the approved PDF once and waits for confirmation. A failed verification stops the run.
- Recommendations come first, followed by keyword searches if room remains. Across recommendation tabs and within each search batch, postings up to 72 hours old get priority. Older and undated jobs remain eligible.
- Each job ID is recorded before Apply. The app checks for duplicate postings, prioritizes different employers and can consider up to three distinct roles per employer. An uncertain submission reserves a slot. The app's maximum is 50 slots per day. Your actual matches and the platform's own limits can be lower.
- Windows asks whether to open the report at completion. If sign-in expires before upload, choose Yes within ten minutes to log in in Chrome and continue. After an upload or application has begun, a lost login stops that run. You can renew for next time.

### Pause, resume or remove the schedule

Choose the single command you need. Pausing prevents future starts. It does not cancel a run already in progress.

| Action | PowerShell command |
| --- | --- |
| Pause | `.\Windows-task.ps1 -Mode Pause` |
| Resume | `.\Windows-task.ps1 -Mode Resume` |
| Remove this installation's scheduled task, keeping local history | `.\Windows-task.ps1 -Mode Uninstall` |
| Verify your settings and PDF offline | `.\.venv\Scripts\python.exe -m naukri check` |
| Rebuild the most recent saved report | `.\.venv\Scripts\python.exe -m naukri report` |

<details>
<summary>Optional one-off live run instead of scheduling</summary>

This **submits real applications** and can run before 8 AM. After reviewing a successful preview, run the following from a Windows machine using India Standard Time.

```powershell
.\.venv\Scripts\python.exe -m naukri run-now --date (Get-Date -Format yyyy-MM-dd)
```

The date must match today in India. A live run claims that date, even if interrupted. Automatic triggers skip an already claimed date. Keep the history and run records intact.

</details>

## Read the results

All real reports stay under `Reports\`. Use dated copies to compare days. Cross-check confirmed jobs in [Naukri Application History](https://www.naukri.com/myapply/historypage).

| File | What to check |
| --- | --- |
| `daily.html` | Daily totals and named employers |
| `latest.html` | Latest live result, résumé status and interruptions |
| `applications.csv` | Confirmed applications and evidence |
| `manual-review.txt` | Uncertain outcomes, unfinished questions, other flagged jobs and employer-site openings |
| `company-sites.csv` | Companies with external application steps |
| `screening-questions.csv` | Outstanding recruiter prompts |
| `YYYY-MM-DD-filters.html` and `YYYY-MM-DD-filters.csv` | First recorded outcome for each listing and counts by source |

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| Python command missing | Install Python 3.11+ and reopen PowerShell. Try `python` if the `py` launcher is missing. |
| Chrome fails to open | Install regular Google Chrome. The live worker uses a separate visible window. |
| Account name or PDF mismatch | Check the exact profile name and filename on Naukri. If you replaced the PDF, attach it on Naukri first, run `.\Setup.cmd --update-resume` and repeat the preview. |
| Login expired | Run **Renew-login.cmd**. An existing login in your everyday Chrome window is separate. |
| 403, CAPTCHA, quota or verification prompt | Stop and check Naukri directly. The worker does not bypass access controls. |
| No applications today | Check Task Scheduler, the report date and `private\scheduler.log`. Confirm the PC was signed in and online after 8 AM. Check for a previous run that already claimed today. |
| Script execution blocked by Windows | Review local script policy with your administrator. Preview and the one-off command remain separate from the scheduler. |
| Report locked by Excel | Close the spreadsheet and check the dated file or the copy ending in `-new`. |

### Updates and privacy

Pause the schedule and wait for any active run to finish before updating. For a Git checkout, use `git pull --ff-only`, then `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`. Review the changes and run **Sign-in.cmd** again before resuming.

Keep `config.toml`, `private\`, `Reports\` and `.venv\` on your PC. The saved session uses Windows protection tied to your account. The PDF, answers and reports are ordinary local files. Protect access to them. Never attach real account files, logs or screenshots to an issue or pull request. Avoid deleting application history to force a retry.

## Contributing and license

Fork the repository, work on a separate branch and submit a pull request. See [CONTRIBUTING.md](CONTRIBUTING.md) for the offline test suite and screenshot instructions.

**Source-available under [Apache License 2.0 with Commons Clause v1.0](LICENSE).** Personal use, modifications and contributions are welcome. The license excludes selling the software as defined by the Commons Clause, including paid products or services whose value comes entirely or substantially from its functionality. Keep both license notices when sharing changes. Read the [full terms](LICENSE) before redistributing.

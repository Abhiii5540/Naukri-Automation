# Naukri Automation

**Naukri Automation finds matching jobs, applies on your behalf and shows you what still needs your attention.** It runs on your Windows PC using Python, Playwright and Chrome.

After a successful preview, you can run it once or schedule it for **8 AM IST**. If your PC is off at 8, the app can catch up later that day when you're signed in and online.

## What happens during a live run

1. **Résumé refresh.** The app checks your profile and application history. If you're below your daily limit, it re-uploads your approved PDF and verifies the upload.
2. **Job search.** The app checks recommendations and keyword searches together. New installations prioritize the last **72 hours**. If slots remain, it checks day 4, then day 5 and so on. [Choose your own posting window](#choose-how-far-back-to-search) or set a firm cutoff.
3. **Matching.** [Choose which technologies count](#technology-matching) and where they must appear. For example, a Python role that explicitly prefers Java can qualify while one with Java only in Key Skills gets skipped. You can also supply your own titles and skills. Location, experience, pay and expired walk-in checks still apply.
4. **Applications.** It skips known duplicates, prioritizes different employers and uses your saved answers for supported recruiter questions. The default limits are five applications per day and one per employer. You can adjust both.
5. **Daily report.** Open the report from the Windows notification to see what was confirmed or skipped and why. A checklist flags jobs on employer websites, unanswered questions and uncertain submissions.

**Optional résumé comparison.** Compare each job's rule score with a local AI model's assessment of how closely the work matches your résumé. [Semantic and hybrid scores](#semantic-and-hybrid-matching) appear only in reports. Your filters still decide where the app applies.

> [!IMPORTANT]
> **Demo** uses fictional jobs. **Preview** checks real listings without uploading your résumé or applying. **Live mode** can submit applications and screening answers without asking you about each job.
>
> This independent project has no affiliation with Naukri. Check the platform's current terms and use automation only where permitted.

[Try the demo](#try-the-offline-demo) · [Set up](#set-up-your-account) · [Customize matching](#customize-matching) · [Enable scoring](#enable-local-scoring) · [Schedule](#schedule-a-run) · [Reports](#read-the-results) · [Troubleshooting](#troubleshooting) · [Contribute](CONTRIBUTING.md)

![Fictional daily dashboard showing five confirmed applications and the match score comparison for 24 listings](docs/report.png)

*In this fictional demo, 24 listings led to five confirmed applications at five employers. Three jobs required a visit to the employer’s website and one had an unanswered interview question.*

## Try the offline demo

You only need [Python 3.11 or newer](https://www.python.org/downloads/windows/) for the demo. No Naukri account, résumé, browser automation or installed packages are required.

1. [Download the ZIP](https://github.com/Abhiii5540/Naukri-Automation/archive/refs/heads/main.zip), right-click it and choose **Extract All**. Alternatively, use Git in PowerShell.

   ```powershell
   git clone https://github.com/Abhiii5540/Naukri-Automation.git
   cd Naukri-Automation
   ```

2. Open the extracted folder that contains `README.md`. Double-click **Demo.cmd**. The demo opens `demo-reports/daily.html` in your browser.
3. Click **Match scores** to compare the 24 fictional listings. Select **Confirmed** to see the five submissions, then **Skipped** to see why a job with high similarity can still miss a requirement.
4. Use **Filter breakdown** to see which searches produced those listings. Open **Full run report** for individual outcomes or `demo-reports/manual-review.txt` for the follow-up checklist.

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
| Indian cities or Remote | `Pune, Bengaluru, Remote` | Lists acceptable options in priority order. Leave blank for all India |
| Only these locations? | `yes` | Excludes other places. Choose `no` to keep them eligible |
| Maximum posting age | `0` | No upper age limit. Enter `7` to exclude jobs older than one week |
| Priority window | `72` hours | Checks these first across recommendations and searches |
| Daily limit | `5` | Reserves at most five slots, including applications already seen today |
| Roles per employer | `1` | Prioritizes different companies |
| Custom job titles | Press Enter | Uses the built-in developer and consultant rules. Enter titles for [custom matching](#custom-roles) |
| Require Java or a Java framework? | `yes` | Looks for Java or its ecosystem in the title or job description |
| Customize Java matching? | `no` | Keeps the [default technology rules](#technology-matching). Choose `yes` to select evidence and language combinations |
| FLEXCUBE and banking exceptions | `no` to each | Optionally allow either type of role without Java |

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

Edit **`config.toml`** in the project folder. Use [config.example.toml](config.example.toml) as a reference. Replace the keys in the existing `[filters]` and `[run]` sections. Keep the other settings, including `[account]`, and avoid duplicate headings or keys. Run **Sign-in.cmd** again to preview your changes before going live.

### Technology matching

**Using the Java defaults?** The app reads the title and job description for each candidate from recommendations and searches. It checks where a skill appears. An explicit preference for Java counts. A Java tag or a mention under “Nice to have” alone does not.

| What the employer says | Default Java decision when the other filters pass |
| --- | --- |
| Java required, Spring Boot and REST APIs | Eligible, with priority over language alternatives when other priorities tie |
| Java or Python | Eligible because Java is an accepted alternative |
| Python mandatory, Java preferred | Eligible through `java_preferred_with` |
| Java + Python + Cloud, with no clear primary language | Eligible through `java_mixed_with` |
| Strong Python required, Java only in Key Skills or under “Nice to have” | Skipped |
| Java + Go, with no clear primary language | Manual review unless you add Go to `java_mixed_with` |
| JavaScript and React only | Skipped. JavaScript is a separate language |

**First setup** — Choose **Customize Java matching? → yes** to change the defaults. Pick where to look for skills, then enter two comma-separated lists. Press Enter to keep Python in each list or type `none` to clear a list.

**Already installed?** Keep your private `config.toml`. Edit or add these keys once under its existing `[filters]` heading. Java mode uses the following defaults when these keys are missing.

```toml
skill_evidence = "requirements"
java_preferred_with = ["Python"]
java_mixed_with = ["Python"]
```

The lists are independent. For example, set `java_preferred_with = []` and `java_mixed_with = ["Python", "Go"]` to skip jobs that require Python even when Java is preferred, while accepting unclear Java + Python and Java + Go combinations. A clear requirement for a different backend still needs an explicit Java preference and permission in the first list. Clearing both lists leaves genuine alternatives such as “Java or Python” eligible.

Both lists accept `Python`, `Go`, `PHP`, `Ruby`, `Rust`, `C#`, `.NET`, `Scala`, `C++`, `Perl`, `Django`, `Laravel` and `Rails`. For a different primary stack, use [custom roles](#custom-roles).

| Wizard choice | `skill_evidence` | Where the app looks for skills |
| --- | --- | --- |
| 1 | `"requirements"` | Title, responsibilities, requirements and explicit preferences. Default for Java |
| 2 | `"requirements_and_tags"` | The above plus Key Skills tags |
| 3 | `"full_listing"` | Title, tags and the whole description, including optional sections. Default for custom roles |

These rules use wording and section headings. The app can miss context when an employer formats a listing unusually. Tags can still contribute to ranking and report scores even when they cannot qualify a job.

> [!IMPORTANT]
> After upgrading an existing Java setup, run **Sign-in.cmd** and review `Reports\preview.html` before the next live run. The updated Java rules require a fresh preview, even if your configuration file hasn't changed. A preview leaves your résumé and applications untouched.

### Java and banking example

This example targets Java development and two kinds of banking work. Change the list of cities, their order, the posting windows and the daily limits to suit your search. The wizard leaves both banking exceptions off unless you opt in.

```toml
[filters]
custom_titles = []
custom_skills = []
require_java = true
skill_evidence = "requirements"
java_preferred_with = ["Python"]
java_mixed_with = ["Python"]
allow_flexcube = true
allow_banking_consultants = true
preferred_locations = ["Bengaluru", "Remote", "Gurugram", "Noida", "Delhi", "Hyderabad"]
restrict_locations = true
preferred_age_hours = 72
max_age_days = 0

[run]
recommended = true
queries = ["Java Developer", "Java Full Stack Developer", "Oracle FLEXCUBE", "Banking Consultant"]
additional_queries = ["Spring Boot Developer", "Java Backend Engineer"]
priority_queries = ["Java Developer"]
salary_queries = []
max_submissions = 5
max_per_employer = 1
```

| Example listing | Result with those settings, assuming other checks pass |
| --- | --- |
| Backend Engineer, Java or Python, Bengaluru, 1 day old | Eligible. Roles that explicitly require Java rank higher within the same city and pass |
| Full Stack Developer, Spring Boot and React, remote, 2 days old | Eligible in the first pass |
| Backend Developer, Go and REST APIs, Noida, 3 hours old | Skipped because there is no Java-stack evidence |
| FLEXCUBE Consultant, PL/SQL, Hyderabad, 5 days old | Eligible after the first 72 hours and day 4 if a slot remains |
| Java Developer, Jaipur only, 6 hours old | Skipped because Jaipur is outside the list |
| Java Developer, Bengaluru, 8 days old | Eligible after day 7. Set `max_age_days = 7` to skip it |
| Freshly reposted Java walk-in with a past event date | Skipped because the event has ended |

**Role rules.** With `require_java = true`, Java, Core Java, J2EE, J2SE, Spring, Spring Boot, Spring MVC or Hibernate can qualify development roles, including mixed stacks. JavaScript alone does not count as Java. Kafka, APIs, microservices, React and Node.js alone are also insufficient. The FLEXCUBE and banking consultant switches are independent. Unrelated roles such as training and testing stay excluded.

For broader built-in matching, use `require_java = false` with `broad_role_matching = true`. This permits additional backend and full-stack matches, including some jobs that mention only APIs or React. Choose custom titles below for a different profession.

### Location and posting windows

- **Location.** Enter individual Indian cities or `"Remote"` in the order you want. With `restrict_locations = true`, at least one option must match. Bangalore and Bengaluru, Gurgaon and Gurugram, and New Delhi and Delhi are equivalent. A regional label such as Delhi/NCR needs its own entry. With `false`, other Indian locations remain eligible and preferences affect scoring. Search settings alone never authorize a relocation answer. Review [screening.example.toml](screening.example.toml) separately.
- **Daily limits.** Set `max_submissions` from 1 to 50 and `max_per_employer` from 1 to 3. Each age pass prioritizes different employers before a second or third distinct role at the same company. The app can finish below your target.

### Choose how far back to search

**New installs** prioritize the last three days and then consider older openings one day at a time. **Upgrading?** Your existing `config.toml` stays in place. If it says `max_age_days = 7`, the seven-day limit remains active until you change it.

Edit these two keys under the existing `[filters]` section of `config.toml`, save, then run **Sign-in.cmd** to preview the results.

| Your preference | `preferred_age_hours` | `max_age_days` |
| --- | ---: | ---: |
| Last 72 hours first, then older jobs as needed | `72` | `0` |
| Last 72 hours first, stop at one week | `72` | `7` |
| Last 24 hours first, stop at two weeks | `24` | `14` |
| Only the last 48 hours | `48` | `2` |

`preferred_age_hours` is a positive whole number. `max_age_days` is a whole number of days. **Zero removes only the posting-age cutoff.** A positive limit must cover the priority window. The daily application and time limits still apply.

**Example.** With five slots and the default windows, suppose three jobs from the last 72 hours qualify. One more match on day 4 leaves one slot. If day 5 has no matches, the app checks day 6 next. Every opening still has to pass your role, location, pay, experience, employer and duplicate checks.

The app reads the posting date from the job card and the listing header, then checks again before applying. Without an upper limit, it groups “1 week ago” with day 7 and “3+ weeks ago” with day 21 or later. These are estimates. With a fixed cutoff, a rounded label that cannot establish eligibility needs a more precise date. Unresolved dates and unclear interview schedules go to manual review.

<details>
<summary>Optional live recheck after widening today's cutoff</summary>

If today's run finished below your limit, you can **submit additional applications** once that same day. Increase only `max_age_days` or change a positive value to `0`. Run **Sign-in.cmd** again and review the new preview. Then run this command in PowerShell from the project folder on a PC using India Standard Time.

```powershell
.\.venv\Scripts\python.exe -m naukri run-now --date (Get-Date -Format yyyy-MM-dd) --extend-age
```

The app requires a completed run, a verified résumé upload, a confirmed application in Naukri history and unused slots. It refreshes recommendations and the first search pages, then rechecks unattempted listings held back by age. It keeps the original upload, earlier attempts and daily limits. If Naukri has already reported a quota stop, wait for the next day.

You can skip this command and let the next scheduled run use your previewed settings.

</details>

### Custom roles

Enter `Data Analyst, BI Analyst` in the wizard and `SQL, Power BI` at the skills prompt. Pick [where skills count](#technology-matching). When asked **Require all listed skills?**, choose `no` for either SQL or Power BI, or `yes` to require both. An empty skills list skips the skill check.

A nonempty `custom_titles` list replaces the built-in Java and consulting rules. At least one title phrase must match. Excluded titles take precedence. Matching uses case-insensitive literal words and phrases, so include variants when needed. Age, location, pay and experience checks still apply.

To edit manually, replace the relevant keys in the existing sections of `config.toml`. Avoid duplicating section headings or keys.

```toml
[filters]
custom_titles = ["Data Analyst", "BI Analyst"]
custom_skills = ["SQL", "Power BI"]
custom_skill_match = "any"  # Use "all" to require both SQL and Power BI
skill_evidence = "full_listing"
require_java = false
preferred_locations = ["Jaipur", "Remote"]
restrict_locations = true
preferred_age_hours = 24
max_age_days = 4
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

## Semantic and hybrid matching

**Why did one Java Developer job get an application while another was skipped?** Open **Match scores** in the daily dashboard. The **Outcome** column explains the decision. The three scores help you compare jobs, including ones the filters skipped.

![Offline comparison showing outcome filters, match scores and skills for four fictional roles](docs/scores.png)

| Score | What it measures |
| --- | --- |
| **Rule / 109** | The existing matcher awards points for location, experience, pay, preferred skills and certain role combinations. Some checks can stop a listing before it earns a score. |
| **Semantic / 100** | How closely the résumé and listing describe similar work, even when the wording differs. For example, “built REST APIs for payments” and “developed payment services” can be related. |
| **Hybrid / 100** | A comparison ranking that gives 60% weight to semantic similarity and 40% to the rule score scaled to 100. Use it to compare listings. It cannot predict a callback. |

### Two examples from the demo

- **Acorn Harbor** scored **64** on rules and **78.0** on similarity. Its hybrid score is **70.3**. Java, Spring Boot, SQL and REST appear in both texts. Kafka appears under **Check résumé** because the résumé text doesn't mention it. That alone can't tell you whether the applicant has used Kafka.
- **Nimbus Harbor** scored **82.0** on similarity. The role paid ₹8–10 LPA against a ₹12 LPA minimum, so the rules skipped it before assigning points. The dashes under Rule and Hybrid mean the scores are unavailable. A higher similarity score cannot override a filter.

The demo uses fictional inputs and the same hybrid calculation as a live report.

```text
Hybrid = 0.60 × Semantic + 0.40 × (Rule ÷ 109 × 100)
       = 0.60 × 78.0     + 0.40 × (64 ÷ 109 × 100)
       = 70.3
```

<details>
<summary>How the model and rule points work</summary>

[MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) turns the approved PDF text and the available job text into lists of numbers called embeddings. The local [scorer](naukri/embedding_worker.py) breaks long text into overlapping 256-token windows and combines them into one vector per document. It calculates cosine similarity between the two vectors, sets negative values to zero and multiplies by 100.

The [rules](naukri/matching.py) start at 40 points once the initial checks pass. They can add up to 10 for location, 10 for experience, 20 for salary, 20 for distinct preferred skills and 9 for specific Java and full-stack matches. The shared ceiling is 109. Custom titles and shorter skill lists can have lower attainable totals.

Skill labels come from matching preferred terms and aliases in the two texts. They are separate from the embedding calculation. Compare rows with similar coverage, since a full description gives more context than a card snippet or title.

</details>

### Enable local scoring

The comparison is **off by default**. After [account setup](#set-up-your-account), open PowerShell in the project folder. Use 64-bit Python 3.11–3.14 on an x64 Windows PC with AVX2 support and a readable PDF with selectable text. No GPU, AI subscription or API key is needed.

1. Run the installer once while online.

   ```powershell
   .\.venv\Scripts\python.exe -m naukri.matcher_files
   ```

2. Look for **MiniLM offline CPU check passed** and **Local match comparison enabled**. The installer creates a separate Python environment, installs [optional packages](requirements-matching.txt), downloads and verifies the model and tokenizer, and tests them with sample text. It does not start or schedule applications.
3. After your next [live run](#schedule-a-run), open `Reports\daily.html` and choose **Match scores**. Use **Confirmed** to inspect submitted jobs, **Skipped** to review exclusions, or **Download scores CSV** to compare rows in a spreadsheet. The offline demo works without this installation. The sign-in preview stays read-only and does not generate scores.

The app scores listings on your PC **after Chrome closes**. It uses the job text already seen during the run. Scoring does not open extra listings, change application order, submit answers or send your résumé to an AI service. The optional Python environment and model files live under `private\matcher-env\` and `private\matcher\`. The latter also holds the cached résumé vector, skill labels and dated score files. Keep both folders private.

To turn off future scoring while keeping your downloads and reports, run the following command. Run the installer again to re-enable it.

```powershell
.\.venv\Scripts\python.exe -m naukri.matcher_files --disable
```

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
- Recommendations and keyword searches share the same [location and posting windows](#location-and-posting-windows). A recent search match can take priority over an older recommendation.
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

![Confirmed applications in the fictional daily report with rule, semantic and hybrid scores beside each job ID and confirmation source](docs/confirmed.png)

*The dashboard keeps confirmation evidence beside each job. To see the reason for a skip or the skills behind a comparison, open **Match scores**.*

| File | What to check |
| --- | --- |
| `daily.html` | Daily totals, named employers and optional scores for each confirmed application |
| `YYYY-MM-DD-matches.html` | Optional comparison of all recorded listings with outcome filters, skill labels and text coverage |
| `YYYY-MM-DD-matches.csv` | The same scores, outcomes, skills and job links for a spreadsheet |
| `latest.html` | Latest live result, résumé status and interruptions |
| `applications.csv` | Confirmed applications and evidence |
| `manual-review.txt` | Uncertain outcomes, unfinished questions, other flagged jobs and employer-site openings |
| `company-sites.csv` | Companies with external application steps |
| `screening-questions.csv` | Outstanding recruiter prompts |
| `YYYY-MM-DD-filters.html` and `YYYY-MM-DD-filters.csv` | First recorded outcome for each listing and counts by source |

<details>
<summary>Estimate scores for an older run</summary>

After [installing the model](#enable-local-scoring), you can estimate scores if your latest saved run was a live run with the same approved PDF. Save any spreadsheets you edited under a different name first. This offline command rebuilds the latest report and its exports without applying.

```powershell
.\.venv\Scripts\python.exe -m naukri report --estimate-scores
```

Existing scores are reused. When only the original listing fields are available, similarity uses the title alone and the rules are recalculated where possible. These rows are labeled **Historical estimate**. A saved sign-in preview cannot be used for this step.

</details>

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
| No **Match scores** link | Check that you [enabled scoring](#enable-local-scoring) before a live run with listings. Try **Demo.cmd** to see the report without applying. |
| Local scoring failed | Verify the PDF has at least 80 characters of extractable text. Scanned or locked PDFs can fail. Rerun the installer to check the model files. |
| Scoring timed out | The model stops after 210 seconds. The app saves application decisions before scoring, so check the ordinary report before taking any further action. |

### Updates and privacy

**Upgrading from a previous version?** Your local `config.toml` is preserved. Older configs without the new keys keep their previous Java policy, India-wide search and no hard age cutoff. To enable the new rules, add the settings from [Customize matching](#customize-matching) to the existing sections. Review `custom_titles` first, since a nonempty list overrides built-in role rules.

Pause the schedule and wait for any active run to finish before updating. For a Git checkout, use `git pull --ff-only`, then `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`. Review the changes and run **Sign-in.cmd** again before resuming.

Keep `config.toml`, `private\`, `Reports\` and `.venv\` on your PC. The saved session uses Windows protection tied to your account. The PDF, answers and reports are ordinary local files. Protect access to them. Never attach real account files, logs or screenshots to an issue or pull request. Avoid deleting application history to force a retry.

## Contributing and license

Fork the repository, work on a separate branch and submit a pull request. See [CONTRIBUTING.md](CONTRIBUTING.md) for the offline test suite and screenshot instructions.

**Source-available under [Apache License 2.0 with Commons Clause v1.0](LICENSE).** Personal use, modifications and contributions are welcome. The license excludes selling the software as defined by the Commons Clause, including paid products or services whose value comes entirely or substantially from its functionality. Keep both license notices when sharing changes. Read the [full terms](LICENSE) before redistributing.

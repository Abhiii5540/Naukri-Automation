# Contributing to Naukri Automation

Naukri Automation is source-available under [Apache 2.0 with Commons Clause v1.0](LICENSE). Read the license before contributing or reusing the code.

## Start with a fork

1. [Fork the repository](https://github.com/Abhiii5540/Naukri-Automation/fork) into your account. Clone your fork into a **separate folder** so changes cannot affect a scheduled installation.
2. Create a branch for one fix or feature. For example, use `fix/posted-age` for a posting date parsing change.
3. Use fictional jobs and local HTML fixtures. For a date parsing fix, test that a card showing “2 hours ago” ranks ahead of “4 days ago” and that “Recruiter active 2 hours ago” does not count as a posting date.

## Test from the project root

Use PowerShell on Windows with Python 3.11 or later and Google Chrome installed. Installing dependencies needs internet access. The tests and demo run offline, without a Naukri login, résumé or scheduled task.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

For report changes, inspect the fictional dashboard and regenerate the README screenshots.

```powershell
.\.venv\Scripts\python.exe -m naukri.demo
Start-Process .\demo-reports\daily.html
.\.venv\Scripts\python.exe -m docs.screenshots
```

## Submit a pull request

Review the staged changes before pushing your branch to your fork. Keep local configuration, screening answers, PDFs, cookies, browser traces, real reports and personal screenshots out of commits, issues and PRs. Use the offline demo for images.

Open a pull request against the [upstream repository](https://github.com/Abhiii5540/Naukri-Automation)'s default branch. Explain what changed, include test results and call out any effect on live applications, duplicate checks or résumé uploads.

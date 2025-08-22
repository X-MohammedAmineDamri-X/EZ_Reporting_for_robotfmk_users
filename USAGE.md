# 🧪 RFReportX – Usage Guide for Testers

This guide explains how **you**, as a user of the `RFReportX` library, can integrate it into your own Robot Framework project and benefit from its reporting features.
By Mohammed Amine DAMRI
---

## 📦 Prerequisites

Make sure you have the following installed:

```bash
pip install robotframework
pip install psutil requests
pip install robotframework-seleniumlibrary  # or robotframework-browser

# Your project structure should be smething like 
your-test-project/
├── libs/
│   └── rf_reportx.py          # Copy the RFReportX file here
├── tests/
│   └── my_test.robot          # Your test cases
├── resources/
│   └── variables.robot        # (Optional)
│   └── keywords.robot         # (Optional)
├── reportx/                   # Will be auto-generated for report output
├── README.md
└── .gitignore
# f robot file ghaddir 
*** Settings ***
Library    libs/rf_reportx.py    output_dir=reportx    slack_webhook=${SLACK_HOOK}

Suite Setup    Initialize ReportX    env=staging    project=MyApp    build_id=42

# f tests 
*** Test Cases ***
Test Login Functionality
    [Tags]    smoke
    Log    Starting test
    Add Tag To Current Test    important
    Attach Text    Context    Logging in with valid credentials
    Capture Full Failure Context

# export json report 
Export Results Json    results.json

# optional (gha libghiti)
Notify Slack     All tests completed for MyApp

Make sure to provide a valid Slack webhook via:
Library import argument: slack_webhook=https://hooks.slack.com/...

###########################################################
🙋 FAQ

Q: Do I need to write any custom keywords to use RFReportX?
A: No. You can use the built-in ones provided by the library.

Q: Will this work without Selenium or Browser?
A: Yes. Screenshot features will be skipped if no browser driver is available.

Q: Can I use this in CI/CD?
A: Absolutely. Just make sure your environment has rf_reportx.py and the required Python packages.
############################################################ Happy Testing! 🎯
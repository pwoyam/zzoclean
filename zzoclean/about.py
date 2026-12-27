"""Information about the creator and the project (used by the About modal)."""

PROJECT_NAME = "zzoClean"
PROJECT_DESCRIPTION = (
    "Cross-platform Mac & Windows system cleaner, disk analyzer and app uninstaller "
    "with a native macOS-style interface."
)
PROJECT_VERSION = "1.0.0"
PROJECT_LICENSE = "MIT"
PROJECT_YEAR = "2026"

CREATOR_NAME = "Pouya"
CREATOR_USERNAME = "pwoyam"
CREATOR_EMAIL = ""
CREATOR_WEBSITE = ""

CREATOR_GITHUB = "https://github.com/pwoyam"
CREATOR_TELEGRAM = "https://t.me/pwoyam"
CREATOR_TWITTER = ""
CREATOR_LINKEDIN = ""
CREATOR_INSTAGRAM = ""

REPO_URL = "https://github.com/pwoyam/zzoclean"
ISSUES_URL = "https://github.com/pwoyam/zzoclean/issues"


def as_dict():
    return {
        "project_name": PROJECT_NAME,
        "project_description": PROJECT_DESCRIPTION,
        "project_version": PROJECT_VERSION,
        "project_license": PROJECT_LICENSE,
        "project_year": PROJECT_YEAR,
        "creator_name": CREATOR_NAME,
        "creator_username": CREATOR_USERNAME,
        "creator_email": CREATOR_EMAIL,
        "creator_website": CREATOR_WEBSITE,
        "github": CREATOR_GITHUB,
        "telegram": CREATOR_TELEGRAM,
        "twitter": CREATOR_TWITTER,
        "linkedin": CREATOR_LINKEDIN,
        "instagram": CREATOR_INSTAGRAM,
        "repo_url": REPO_URL,
        "issues_url": ISSUES_URL,
    }

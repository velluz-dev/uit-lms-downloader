"""
UIT LMS Downloader
==================
Publisher: Hein Thu Aung (), UIT Student

Downloads your course files from the UIT Moodle LMS (lms.uit.edu.mm and
lms-archive.uit.edu.mm) and arranges them as

    <Download folder>/<Course>/<Lectures|Tutorials|Assignments|Others>/<Week>/<file>

* Runs only on your own computer. Your password is sent only to the UIT LMS
  (over HTTPS) to get a Moodle app token, and is never written anywhere.
  Only the token is saved, inside Windows Credential Manager (or the macOS /
  Linux keychain) through the `keyring` library.
* Skips exact duplicates (same content, even with a different name), including
  files you already downloaded by hand into the download folder.
* Builds index.html in the download folder: every file with its upload time,
  plus assignment open/due dates.
* Optional daily auto-sync through Windows Task Scheduler.

Package layout
    constants      app name, version, sites, file types
    config         settings file and app folders
    credentials    saved tokens (keychain) and remembered password (DPAPI)
    moodle         Moodle web-service client
    naming         folder names, semesters, categories
    db             local SQLite state
    sync           the sync engine
    pending        files waiting for the user's OK
    index_page     index.html builder
    notifications  Windows toasts
    scheduler      daily Task Scheduler job
    gui/           desktop window
    cli            command line entry point
"""

from .constants import APP_NAME, APP_VERSION

__version__ = APP_VERSION
__all__ = ["APP_NAME", "APP_VERSION", "__version__"]

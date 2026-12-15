'''
Author:     Sai Vignesh Golla
LinkedIn:   https://www.linkedin.com/in/saivigneshgolla/

Copyright (c) 2024-2026 Sai Vignesh Golla

License:    MIT License
            https://opensource.org/license/mit
            
GitHub:     https://github.com/GodsScion/Auto_job_applier_linkedIn

Support me: https://github.com/sponsors/GodsScion

version:    26.01.20.5.08
'''


# Imports
import os
import sys
import csv
import re
import time
import pyautogui
from urllib.parse import parse_qs, urlencode, urlparse

# Raise the CSV field-size cap so very long job descriptions don't trip the writer.
csv.field_size_limit(1000000)

from random import choice, shuffle
from datetime import datetime

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support.select import Select
from selenium.webdriver.remote.webelement import WebElement
from selenium.common.exceptions import NoSuchElementException, ElementClickInterceptedException, NoSuchWindowException, ElementNotInteractableException, TimeoutException, InvalidSessionIdException, StaleElementReferenceException, WebDriverException

from config.personals import *
from config.questions import *
from config.search import *
from config.secrets import use_AI, username, password, ai_provider
from config.settings import *

from modules.open_chrome import *
from modules.helpers import *
from modules.clickers_and_finders import *
from modules.validator import validate_config

if use_AI:
    from modules.ai.connections import create_ai_client, extract_skills, answer_question, close_ai_client

from typing import Literal


pyautogui.FAILSAFE = False


#< Global Variables and logics

if run_in_background == True:
    run_non_stop = False

# pyautogui's alert/confirm are blocking Tk modals. Nobody can click them in a headless
# run, nor when app.py launches this through Popen with stdout redirected to a log file,
# so the process hangs forever and reads as "the bot does nothing". Work that out once
# and degrade every dialog in this file to a log line.
interactive_session = not run_in_background and bool(getattr(sys.stdout, "isatty", lambda: False)())
if not interactive_session:
    pause_at_failed_question = False
    pause_before_submit = False
    pause_after_filters = False
    def _suppressed_dialog(text: str = "", title: str = "", *args, **kwargs) -> None:
        print_lg(f'[Dialog suppressed, non-interactive run] {title}: {text}')
        return None
    pyautogui.alert = _suppressed_dialog
    pyautogui.confirm = _suppressed_dialog

first_name = first_name.strip()
middle_name = middle_name.strip()
last_name = last_name.strip()
full_name = first_name + " " + middle_name + " " + last_name if middle_name else first_name + " " + last_name

useNewResume = True
randomly_answered_questions = set()
# Questions the LAST `answer_questions` pass could not answer at all - reset every pass.
# Two identical passes in a row means the form can never advance on its own.
unanswered_questions = set()

class StoppedBeforeSubmit(Exception):
    '''
    Raised when `stop_before_submit` deliberately halts a fully-filled application at the
    Review step. Nothing failed - the bot did exactly what it was told - so this is counted
    as a skip, not a failure, and must not be logged to the failed-applications CSV.
    '''


class UnansweredQuestions(Exception):
    '''
    Raised when required questions have no answer in `config/questions.py`. The job is
    skipped, not failed - there is nothing broken to retry, the user has to add answers.
    '''


class BlacklistedCompanyError(Exception):
    '''Raised only when a configured company blacklist term actually matches.'''


tabs_count = 1
easy_applied_count = 0
external_jobs_count = 0
failed_count = 0
skip_count = 0
dailyEasyApplyLimitReached = False

re_experience = re.compile(
    r'[(]?\s*(\d+)\s*[)]?\s*(?:[-–—]\s*\d+|to\s*\d+|\+)?\s*year[s]?\b',
    re.IGNORECASE,
)

desired_salary_lakhs = str(round(desired_salary / 100000, 2))
desired_salary_monthly = str(round(desired_salary/12, 2))
desired_salary = str(desired_salary)

current_ctc_lakhs = str(round(current_ctc / 100000, 2))
current_ctc_monthly = str(round(current_ctc/12, 2))
current_ctc = str(current_ctc)

notice_period_months = str(notice_period//30)
notice_period_weeks = str(notice_period//7)
notice_period = str(notice_period)

aiClient = None
about_company_for_ai = None  # filled in later, once we're processing a specific job

# Dry run: fill everything in, reach the Review step, then discard instead of submitting.
# Belongs in config/settings.py; read defensively so an older config keeps working.
stop_before_submit = globals().get("stop_before_submit", False)

# "Are you legally authorized to work here?" is a different question from "do you need
# sponsorship?". Belongs in config/questions.py; read defensively so an older config keeps
# working instead of dying with a NameError on the first Easy Apply dropdown.
legally_authorized = globals().get("legally_authorized", "Yes")

#>


#< Login Functions
# The login page is React now: no <form>, no button[type=submit], empty name attributes and
# ids that are regenerated useId() values. Visible text is the only stable handle left, and it
# has to be an EXACT match - "Sign in with Apple" sits above the real button in the DOM and a
# contains() would pick that one.
sign_in_button_xpath = '//button[normalize-space(.)="Sign in"]'
# The same rewrite removed id="username" / id="password" and name="session_key". `type` is all
# that is left, and the page renders a hidden duplicate of both fields - hence first-displayed.
login_email_css = "input[type='email']"
login_password_css = "input[type='password']"


def fill_visible_input(by: str, value: str, text: str, time: float = 5.0) -> None:
    '''
    Types `text` into the first *displayed* element matching the locator.
    LinkedIn renders hidden 0x0 duplicates of the login fields and `find_element` returns
    the hidden one first, so anything typed into it goes nowhere.
    '''
    field = WebDriverWait(driver, time).until(
        lambda d: pick_first_displayed(d.find_elements(by, value)))
    field.clear()
    human_type(field, text)


def is_logged_in_LN() -> bool:
    '''
    Function to check if user is logged-in in LinkedIn
    * Returns: `True` if user is logged-in or `False` if not
    '''
    # The feed URL now carries query params (?trk=...), so match a prefix, not the whole URL.
    if driver.current_url.startswith("https://www.linkedin.com/feed"): return True
    if try_linkText(driver, "Sign in"): return False
    # click=False: this is a check, it must not press Sign in as a side effect.
    if try_xp(driver, sign_in_button_xpath, False):  return False
    if try_linkText(driver, "Join now"): return False
    print_lg("Didn't find Sign in link, so assuming user is logged in!")
    return True


def login_LN() -> None:
    '''
    Function to login for LinkedIn
    * Tries to login using given `username` and `password` from `secrets.py`
    * If failed, tries to login using saved LinkedIn profile button if available
    * If both failed, asks user to login manually
    '''
    # Find the username and password fields and fill them with user credentials
    driver.get("https://www.linkedin.com/login")
    if (
        not username.strip()
        or not password.strip()
        or username == "username@example.com"
        or password == "example_password"
    ):
        message = "LinkedIn credentials are blank or incomplete. Please sign in manually or choose Continue with Google."
        pyautogui.alert(message, "Login Manually", "Okay")
        print_lg(message)
        manual_login_retry(is_logged_in_LN, 2)
        return
    try:
        wait.until(EC.presence_of_element_located((By.LINK_TEXT, "Forgot password?")))
        try:
            fill_visible_input(By.CSS_SELECTOR, login_email_css, username)
        except Exception as e:
            logger.warning("Couldn't find username field. %s", e)
        try:
            fill_visible_input(By.CSS_SELECTOR, login_password_css, password)
        except Exception as e:
            logger.warning("Couldn't find password field. %s", e)
        # Find the login submit button and click it. Only one of the duplicated "Sign in"
        # buttons is on screen, so this has to click the displayed one.
        if not wait_xp_click(driver, sign_in_button_xpath):
            raise NoSuchElementException("No visible Sign in button on the login page")
    except Exception as e1:
        try:
            profile_button = find_by_class(driver, "profile__details")
            profile_button.click()
        except Exception as e2:
            logger.warning("Couldn't Login! %s %s", e1, e2)

    try:
        # Wait until we land on the feed. That URL now carries query params, so match a prefix.
        wait.until(EC.url_contains("linkedin.com/feed"))
        return print_lg("Login successful!")
    except Exception as e:
        logger.warning("Seems like login attempt failed! Possibly due to wrong credentials or already logged in! Try logging in manually! %s", e)
        manual_login_retry(is_logged_in_LN, 2)
#>



def get_applied_job_ids() -> set[str]:
    '''
    Function to get a `set` of applied job's Job IDs
    * Returns a set of Job IDs from existing applied jobs history csv file
    '''
    job_ids: set[str] = set()
    try:
        with open(file_name, 'r', encoding='utf-8') as file:
            reader = csv.reader(file)
            for row in reader:
                job_ids.add(row[0])
    except FileNotFoundError:
        print_lg(f"The CSV file '{file_name}' does not exist.")
    return job_ids



def set_search_location() -> bool:
    '''
    Function to set search location
    '''
    try:
        if search_location.strip():
            print_lg(f'Setting search location as: "{search_location.strip()}"')
            search_location_xpath = (
                ".//*[not(@disabled) and not(@aria-hidden='true') and "
                "(self::input or (@contenteditable='true' and @role='textbox')) and ("
                "contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'city') or "
                "contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'location') or "
                "contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'zip') or "
                "contains(translate(@placeholder, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'city') or "
                "contains(translate(@placeholder, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'location') or "
                "contains(translate(@placeholder, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'zip'))]"
            )
            try:
                search_location_ele = wait_for_displayed(driver, search_location_xpath, 5)
            except TimeoutException:
                location_button_xpath = (
                    "//*[self::button or @role='button']["
                    "contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'location') "
                    "or contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'location') "
                    "or contains(translate(@title, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'location')]"
                )
                location_button = wait_for_displayed(driver, location_button_xpath, 3)
                location_button.click()
                search_location_ele = wait_for_displayed(driver, search_location_xpath, 5)

            sleep(1)
            search_location_ele.clear()
            human_type(search_location_ele, search_location.strip())
            sleep(2)
            click_first_search_location_suggestion(search_location)

        return True
    except Exception as e:
        logger.error(
            "Could not set the configured search location %r; stopping instead of searching a different location.",
            search_location.strip(),
            exc_info=e,
        )
        return False


def click_first_search_location_suggestion(location: str) -> None:
    '''Click the first visible LinkedIn autocomplete suggestion for a typed location.'''
    try:
        suggestion = wait_for_displayed(
            driver,
            "//*[@role='listbox']//*[@role='option'] | //*[@role='option']",
            5,
        )
    except (NoSuchElementException, TimeoutException):
        prefix = location.split(",", 1)[0].strip()
        if "'" in prefix and '"' in prefix:
            literal = "concat(" + ', "\'", '.join(
                f"'{part}'" for part in prefix.split("'")
            ) + ")"
        elif "'" in prefix:
            literal = f'"{prefix}"'
        else:
            literal = f"'{prefix}'"
        normalized_prefix = (
            "starts-with(translate(normalize-space(.), "
            "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), "
            f"{literal.lower()})"
        )
        suggestion_xpath = (
            "//*[self::button or self::div or self::li or self::p or self::span "
            "or @role='button' or @role='option']"
            f"[{normalized_prefix}]"
            "[not(ancestor::*[@contenteditable='true'])]"
            f"[not(.//*[{normalized_prefix}])]"
        )
        suggestion = wait_for_displayed(driver, suggestion_xpath, 5)

    scroll_to_view(driver, suggestion)
    suggestion.click()
    buffer(click_gap)


def search_radius_miles() -> str:
    '''Convert LinkedIn's configured kilometer radius to its miles-based URL value.'''
    from decimal import Decimal

    miles = Decimal(search_radius_km) * Decimal("0.62137096")
    value = format(miles, "f")
    return value.rstrip("0").rstrip(".") if "." in value else value


def set_search_radius() -> None:
    '''Set the radius with LinkedIn's distance slider and submit its results control.'''
    if search_radius_km == 40:
        return

    within_button_xpath = (
        "//button[.//span[starts-with(normalize-space(.), 'Within ') "
        "and contains(normalize-space(.), ' km')]]"
    )
    try:
        within_button = wait_for_displayed(driver, within_button_xpath, 2)
    except TimeoutException:
        location_button = wait_for_displayed(
            driver,
            "//*[@role='button' and starts-with(@aria-label, 'Location ')]",
            5,
        )
        location_button.click()
        within_button = wait_for_displayed(driver, within_button_xpath, 5)
    within_button.click()

    radius_slider_xpath = (
        "//h2[normalize-space()='Distance']/following::input[@type='range'][1]"
    )
    radius_slider = wait_for_displayed(driver, radius_slider_xpath, 5)
    minimum = int(radius_slider.get_attribute("min"))
    maximum = int(radius_slider.get_attribute("max"))
    step = int(radius_slider.get_attribute("step"))
    target = int(search_radius_km)
    if not minimum <= target <= maximum:
        raise ValueError(
            f"Configured search radius {target} km is outside LinkedIn's "
            f"slider range ({minimum}-{maximum} km)."
        )
    if step <= 0 or (target - minimum) % step:
        raise ValueError(
            f"Configured search radius {target} km is not selectable on LinkedIn's "
            f"{step} km slider increments."
        )

    scroll_to_view(driver, radius_slider)
    radius_slider.click()
    radius_slider.send_keys(Keys.HOME)
    arrow_steps = (target - minimum) // step
    if arrow_steps:
        radius_slider.send_keys(Keys.ARROW_RIGHT * arrow_steps)

    actual_value = int(radius_slider.get_attribute("value"))
    if actual_value != target:
        raise RuntimeError(
            f"LinkedIn's distance slider stayed at {actual_value} km instead of "
            f"the configured {target} km."
        )

    show_results_xpath = (
        "//h2[normalize-space()='Distance']/following::a"
        "[.//span[normalize-space()='Show results']][1]"
    )
    wait_for_displayed(driver, show_results_xpath, 5).click()

    from decimal import Decimal, InvalidOperation

    expected_miles = Decimal(search_radius_km) * Decimal("0.62137096")

    def configured_distance_is_in_url(browser) -> bool:
        values = parse_qs(urlparse(browser.current_url).query).get("distance", [])
        for value in values:
            try:
                if abs(Decimal(value) - expected_miles) <= Decimal("0.00001"):
                    return True
            except (InvalidOperation, ValueError):
                continue
        return False

    try:
        WebDriverWait(driver, 10).until(configured_distance_is_in_url)
    except TimeoutException as error:
        actual_distance = parse_qs(urlparse(driver.current_url).query).get("distance")
        raise RuntimeError(
            f"LinkedIn did not apply the configured {target} km search radius; "
            f"the results URL has distance={actual_distance!r}."
        ) from error


def build_jobs_search_url(search_term: str) -> str:
    '''Build a safely encoded LinkedIn search URL with its standard search filters.'''
    params = {"keywords": search_term}
    if search_location.strip():
        params["location"] = search_location.strip()
    params["distance"] = search_radius_miles()

    sort_values = {"Most recent": "DD", "Most relevant": "R"}
    if sort_by:
        if sort_by not in sort_values:
            raise ValueError(f"Unsupported LinkedIn sort order: {sort_by!r}")
        params["sortBy"] = sort_values[sort_by]

    date_values = {
        "Past 24 hours": "r86400",
        "Past week": "r604800",
        "Past month": "r2592000",
    }
    if date_posted and date_posted != "Any time":
        if date_posted not in date_values:
            raise ValueError(f"Unsupported LinkedIn date filter: {date_posted!r}")
        params["f_TPR"] = date_values[date_posted]

    if easy_apply_only:
        params["f_AL"] = "true"

    experience_values = {
        "Entry-level": "276001",
        "Senior": "277001",
        "Manager": "278001",
        "Director": "272003",
        "Executive": "279001",
    }
    job_type_values = {
        "Part-time": "273001",
        "Contract": "274001",
        "Internship": "275001",
        "Full-time": "272015",
        "Volunteer": "272002",
    }
    workplace_values = {
        "On-site": "296001",
        "Hybrid": "1621001",
        "Remote": "272001",
    }
    search_attribute_filters = []
    for selected, mapping, param in (
        (experience_level, experience_values, "f_SA_id_227001"),
        (job_type, job_type_values, "f_SA_id_226001"),
        (on_site, workplace_values, "f_SA_id_225001"),
    ):
        if selected:
            unknown_values = [value for value in selected if value not in mapping]
            if unknown_values:
                raise ValueError(
                    f"Unsupported value(s) for LinkedIn filter {param}: {unknown_values!r}"
                )
            search_attribute_filters.append(
                f"{param}:{','.join(mapping[value] for value in selected)}"
            )
    if search_attribute_filters:
        params["f_SAL"] = "$".join(search_attribute_filters)

    return "https://www.linkedin.com/jobs/search/?" + urlencode(params)


def recommended_filter_wait(gap: int) -> int:
    '''Pause between filter sections; only skipped when the user asked for no click gap at all.'''
    return 0 if gap < 1 else 1


JOB_RESULT_CARD_XPATH = (
    "//li[@data-occludable-job-id] | "
    "//*[self::button or @role='button'][.//button[starts-with(@aria-label, 'Dismiss')]]"
)


def wait_for_job_listings(search_term: str) -> bool:
    '''Wait for search results without treating a normal timeout as a closed browser.'''
    try:
        wait.until(EC.presence_of_all_elements_located((By.XPATH, JOB_RESULT_CARD_XPATH)))
        return True
    except TimeoutException as e:
        logger.error(
            "Timed out waiting for LinkedIn job results for %r. Check the search location and filters; "
            "this timeout alone does not mean Chrome closed.",
            search_term,
            exc_info=e,
        )
        return False


def apply_filters() -> bool:
    '''
    Function to apply job search filters
    '''
    try:
        if not set_search_location():
            return False

        ui_filter_groups = (
            companies, location, industry, job_function, job_titles,
            benefits, commitments,
        )
        has_ui_filters = (
            any(ui_filter_groups)
            or bool(salary)
            or under_10_applicants
            or in_your_network
            or fair_chance_employer
        )
        if has_ui_filters:
            recommended_wait = recommended_filter_wait(click_gap)

            wait.until(EC.element_to_be_clickable((By.XPATH, '//button[normalize-space()="All filters"]'))).click()
            buffer(recommended_wait)

            for label, result in (
                ("company", multi_sel_noWait(driver, companies, actions)),
                ("location", multi_sel_noWait(driver, location)),
                ("industry", multi_sel_noWait(driver, industry)),
                ("job function", multi_sel_noWait(driver, job_function)),
                ("job title", multi_sel_noWait(driver, job_titles)),
                ("benefit", multi_sel_noWait(driver, benefits)),
                ("commitment", multi_sel_noWait(driver, commitments)),
            ):
                if not result:
                    raise RuntimeError(f"Could not apply one or more configured {label} filters.")

            for enabled, label in (
                (under_10_applicants, "Under 10 applicants"),
                (in_your_network, "In your network"),
                (fair_chance_employer, "Fair Chance Employer"),
            ):
                if enabled and not boolean_button_click(driver, actions, label):
                    raise RuntimeError(f"Could not enable the {label!r} filter.")

            if salary and not wait_span_click(driver, salary):
                raise RuntimeError(f"Could not select configured salary filter {salary!r}.")

            show_results_button = wait_for_displayed(
                driver,
                '//a[normalize-space()="Show results"] | '
                '//button[contains(translate(@aria-label, "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "apply current filters to show")]',
                5,
            )
            show_results_button.click()
            buffer(3)

        set_search_radius()

        global pause_after_filters
        if pause_after_filters and "Turn off Pause after search" == pyautogui.confirm("These are your configured search results and filter. It is safe to change them while this dialog is open, any changes later could result in errors and skipping this search run.", "Please check your results", ["Turn off Pause after search", "Look's good, Continue"]):
            pause_after_filters = False
        return True

    except Exception as e:
        logger.error("Could not apply the configured LinkedIn search filters; this search will not be processed.", exc_info=e)
        print_lg(f"Search setup failed; stopping before applying to any jobs: {e}")
        return False



def get_page_info() -> tuple[WebElement | None, int | None]:
    '''
    Function to get pagination element and current page number
    '''
    try:
        pagination_element = try_xp(
            driver,
            "//ul[@data-testid='pagination-controls-list']/parent::div",
            False,
        )
        if not pagination_element:
            pagination_element = try_find_by_classes(
                driver,
                ["jobs-search-pagination__pages", "artdeco-pagination", "artdeco-pagination__pages"],
            )
        scroll_to_view(driver, pagination_element)
        current_button = try_xp(
            pagination_element,
            ".//button[@aria-current='true' and starts-with(@aria-label, 'Page ')]",
            False,
        )
        if not current_button:
            current_button = try_xp(
                pagination_element,
                ".//button[contains(@class, 'active')]",
                False,
            )
        if not current_button:
            raise ValueError("The current pagination page button was not found.")
        page_label = current_button.get_dom_attribute("aria-label") or current_button.text
        page_match = re.search(r"\d+", page_label)
        if not page_match:
            raise ValueError(f"Could not read the current page number from {page_label!r}.")
        current_page = int(page_match.group())
    except ValueError:
        logger.info("This LinkedIn results layout has no pagination control; processing the loaded job cards.")
        pagination_element = None
        current_page = None
    except Exception as e:
        logger.warning("Failed to find Pagination element, hence couldn't scroll till end!")
        pagination_element = None
        current_page = None
        print_lg(e)
    return pagination_element, current_page


def click_next_results_page(pagination_element: WebElement, current_page: int) -> bool:
    '''Advance using a freshly queried next button; the saved pagination element may be stale.'''
    next_button_xpaths = (
        "//button[@data-testid='pagination-controls-next-button-visible']",
        f"//button[@aria-label='Page {current_page + 1}']",
    )
    for attempt in range(3):
        try:
            next_button = None
            for xpath in next_button_xpaths:
                buttons = driver.find_elements(By.XPATH, xpath)
                next_button = next((button for button in buttons if button.is_displayed()), None)
                if next_button:
                    break
            if not next_button:
                print_lg(f"\n>-> Didn't find Page {current_page + 1}. Probably at the end of results!\n")
                return False
            scroll_to_view(driver, next_button)
            next_button.click()
            print_lg(f"\n>-> Now on Page {current_page + 1} \n")
            return True
        except StaleElementReferenceException:
            if attempt == 2:
                logger.warning("LinkedIn refreshed the pagination control repeatedly; couldn't click Next.")
                return False
            logger.info("LinkedIn refreshed the pagination control before the click; reacquiring Next.")
    return False



def get_job_main_details(job: WebElement, blacklisted_companies: set, rejected_jobs: set) -> tuple[str, str, str, str, str, bool]:
    '''
    # Function to get job main details.
    Returns a tuple of (job_id, title, company, work_location, work_style, skip)
    * job_id: Job ID
    * title: Job title
    * company: Company name
    * work_location: Work location of this job
    * work_style: Work style of this job (Remote, On-site, Hybrid)
    * skip: A boolean flag to skip this job
    '''
    skip = False
    job_id = job.get_dom_attribute('data-occludable-job-id')
    if not job_id:
        return get_search_results_job_details(job, blacklisted_companies, rejected_jobs)

    # Every class on a job card that carried data is now a rotating random string, so anchor
    # on the artdeco lockup structure instead. The title link is no longer the card's first
    # <a> in every layout either, so address it through the lockup title too.
    job_details_button = job.find_element(By.XPATH, ".//div[contains(@class,'artdeco-entity-lockup__title')]//a")
    scroll_to_view(driver, job_details_button, True)
    # aria-label is the whole title; .text of the link also drags in the verified-badge node,
    # and slicing at the first "\n" silently ate the last character when there wasn't one.
    title = job_details_button.get_dom_attribute('aria-label') or job_details_button.text
    title = title.split("\n")[0].removesuffix(" with verification").strip()
    # The subtitle used to read "Company · Location (Style)". It is now the company alone,
    # and the location moved into its own metadata list.
    company = job.find_element(By.XPATH, ".//div[contains(@class,'artdeco-entity-lockup__subtitle')]").text.strip()
    location_ele = try_xp(job, ".//ul[contains(@class,'job-card-container__metadata-wrapper')]//span[@dir='ltr']", False)
    work_location = location_ele.text.strip() if location_ele else "Unknown"
    work_style = "Unknown"
    if '(' in work_location and ')' in work_location:
        work_style = work_location[work_location.rfind('(')+1:work_location.rfind(')')]
        work_location = work_location[:work_location.rfind('(')].strip()
    
    # Skip if previously rejected due to blacklist or already applied
    if company in blacklisted_companies:
        print_lg(f'Skipping "{title} | {company}" job (Blacklisted Company). Job ID: {job_id}!')
        skip = True
    elif job_id in rejected_jobs: 
        print_lg(f'Skipping previously rejected "{title} | {company}" job. Job ID: {job_id}!')
        skip = True
    try:
        if job.find_element(By.CLASS_NAME, "job-card-container__footer-job-state").text == "Applied":
            skip = True
            print_lg(f'Already applied to "{title} | {company}" job. Job ID: {job_id}!')
    except: pass
    try: 
        if not skip: job_details_button.click()
    except Exception as e:
        logger.warning('Failed to click "%s | %s" job on details button. Job ID: %s!', title, company, job_id)
        # print_lg(e)
        discard_job()
        job_details_button.click() # To pass the error outside
    buffer(click_gap)
    return (job_id,title,company,work_location,work_style,skip)


def get_search_results_job_details(job: WebElement, blacklisted_companies: set, rejected_jobs: set) -> tuple[str, str, str, str, str, bool]:
    '''Read job details from LinkedIn's button-card search-results layout.'''
    skip = False
    card_text = job.text.strip()
    card_lines = [line.strip() for line in card_text.splitlines() if line.strip()]
    if easy_apply_only and not find_bad_word(card_text, ["Easy Apply"]):
        print_lg("Skipping result card without an Easy Apply badge; no detail-pane navigation needed.")
        return ("", card_lines[0] if card_lines else "", "Unknown", "Unknown", "Unknown", True)

    card_text_key = " ".join(card_text.split()).casefold()
    for click_attempt in range(3):
        try:
            job.click()
            break
        except StaleElementReferenceException:
            if click_attempt == 2:
                raise
            logger.info("LinkedIn refreshed a job result before it could be clicked; reacquiring the card.")
            refreshed_cards = driver.find_elements(By.XPATH, JOB_RESULT_CARD_XPATH)
            refreshed_card = None
            for candidate in refreshed_cards:
                try:
                    same_card = " ".join(candidate.text.split()).casefold() == card_text_key
                except StaleElementReferenceException:
                    continue
                if same_card:
                    refreshed_card = candidate
                    break
            if refreshed_card is None:
                raise
            job = refreshed_card

    details_link = wait_for_displayed(driver, "//a[contains(@href, '/jobs/view/')]", 5)
    details_href = details_link.get_attribute("href") or ""
    job_id_match = re.search(r"/jobs/view/(\d+)", details_href)
    job_id = job_id_match.group(1) if job_id_match else ""
    title = (details_link.get_dom_attribute("aria-label") or details_link.text).strip()
    title = title.split("\n")[0].removesuffix(" with verification").strip()

    company = ""
    for _ in range(3):
        try:
            company_links = driver.find_elements(By.XPATH, "//a[contains(@href, '/company/')]")
        except StaleElementReferenceException:
            continue
        for link in reversed(company_links):
            try:
                company = link.text.strip()
            except StaleElementReferenceException:
                continue
            if company:
                break
        if company:
            break
    company = company or "Unknown"
    company = re.sub(r"^Company,\s*", "", company, flags=re.IGNORECASE).strip(" .")

    work_location = "Unknown"
    work_style = "Unknown"
    style_patterns = (("On-site", r"\(?on[- ]site\)?"), ("Remote", r"\bremote\b"), ("Hybrid", r"\bhybrid\b"))
    for line in card_lines:
        for style, pattern in style_patterns:
            match = re.search(pattern, line, re.IGNORECASE)
            if match:
                work_style = style
                work_location = (line[:match.start()] + line[match.end():]).strip(" ()-")
                break
        if work_location != "Unknown":
            break
    if work_location == "Unknown":
        remaining_lines = [
            line for line in card_lines
            if line.casefold() not in {title.casefold(), company.casefold()}
            and not re.search(r"\b(dismiss|viewed|posted|applicant|easy apply|job)\b", line, re.IGNORECASE)
        ]
        if remaining_lines:
            work_location = remaining_lines[0]

    if not job_id or not title or company == "Unknown":
        logger.warning(
            "Could not safely read the job ID, title, or company from LinkedIn's search-results card; skipping it."
        )
        return (job_id, title, company, work_location, work_style, True)

    if company in blacklisted_companies:
        print_lg(f'Skipping "{title} | {company}" job (Blacklisted Company). Job ID: {job_id}!')
        skip = True
    elif job_id in rejected_jobs:
        print_lg(f'Skipping previously rejected "{title} | {company}" job. Job ID: {job_id}!')
        skip = True
    elif re.search(r"\bApplied\b", card_text, re.IGNORECASE):
        print_lg(f'Already applied to "{title} | {company}" job. Job ID: {job_id}!')
        skip = True

    return (job_id, title, company, work_location, work_style, skip)


def get_job_main_details_with_retry(
    job: WebElement,
    result_index: int,
    blacklisted_companies: set,
    rejected_jobs: set,
) -> tuple[str, str, str, str, str, bool] | None:
    try:
        component_key = job.get_dom_attribute("componentkey") or ""
    except StaleElementReferenceException:
        component_key = ""
    component_match = re.fullmatch(r"job-card-component-ref-(\d+)", component_key)
    component_locator = (
        f"//*[@componentkey='job-card-component-ref-{component_match.group(1)}']"
        if component_match else None
    )

    for attempt in range(3):
        try:
            return get_job_main_details(job, blacklisted_companies, rejected_jobs)
        except (StaleElementReferenceException, ElementClickInterceptedException):
            if attempt == 2:
                break
            logger.info("LinkedIn refreshed or blocked a job result while it was being read; reacquiring it.")
            current_cards = driver.find_elements(By.XPATH, component_locator) if component_locator else []
            if current_cards:
                job = current_cards[0]
                continue
            current_cards = driver.find_elements(By.XPATH, JOB_RESULT_CARD_XPATH)
            if result_index >= len(current_cards):
                break
            job = current_cards[result_index]

    logger.warning("Skipping a job result that kept refreshing before its details could be read.")
    return None


def find_bad_word(text: str, words: list[str]) -> str | None:
    '''
    Returns the first entry of `words` that appears in `text` as a whole word, else None.
    A plain substring scan made "java" skip every JavaScript role, so boundaries are
    applied - but only on the alphanumeric edges of the phrase, so ".NET" still matches
    ".NET" and "ASP.NET" while not matching ".NETWORK".
    '''
    for word in words:
        word = str(word).strip()
        if not word: continue
        left = r'(?<!\w)' if word[0].isalnum() or word[0] == '_' else ''
        right = r'(?!\w)' if word[-1].isalnum() or word[-1] == '_' else ''
        if re.search(left + re.escape(word) + right, text, re.IGNORECASE):
            return word
    return None


def label_has(label: str, *words: str) -> bool:
    '''
    Whole-word test for a question label, reusing `find_bad_word`'s boundary rules.
    A plain `'state' in label` matched "...authorized to work in the United States?" and
    answered a work-authorization question with the user's state of residence.
    Word-boundary matching on "state" deliberately does NOT match "States".
    '''
    return find_bad_word(label, list(words)) is not None


def is_total_months_experience_label(label: str) -> bool:
    return (
        label_has(label, 'experience')
        and label_has(label, 'month', 'months')
        and label_has(label, 'additional', 'total')
    )


def is_phone_country_code_label(label: str) -> bool:
    return (
        label_has(label, 'country code', 'calling code', 'dial code', 'dialing code')
        or (label_has(label, 'country') and label_has(label, 'code'))
        or (label_has(label, 'phone', 'mobile') and label_has(label, 'code'))
    )


# Work-authorization wording overlaps the location questions ("United States" contains
# "state") and the two families collide in every branch below, so it is classified first.
visa_terms = ['sponsor', 'sponsors', 'sponsorship', 'visa', 'visas', 'work permit', 'h-1b', 'h1b']
# "Do you already have permission to work here?" - a Yes/No question. Lumping it in with
# citizenship answered it with the descriptive citizenship status, which is not a valid
# option in a Yes/No dropdown, so the fallback mapped it to "No" and told employers the
# applicant was not authorized to work.
authorization_terms = ['employment eligibility', 'legally authorized', 'legally authorised',
                       'authorized to work', 'authorised to work', 'work authorization',
                       'work authorisation', 'right to work']
citizenship_terms = ['citizen', 'citizens', 'citizenship']

# Answer -> dropdown option mapping (see the NoSuchElementException fallback in
# `answer_questions`). Matched with `find_bad_word`, i.e. whole words: 'no' as a substring
# lives inside "**No**n-citizen ...", "not", "none" and "know".
decline_terms = ['decline', 'prefer not', 'not wish', "don't wish", 'not want', 'rather not']
negation_terms = ['no', 'not', 'never', "don't", "doesn't", "won't", "can't", 'cannot',
                  'disagree', 'decline']

# Checkbox labels that carry legal weight: attestations, certifications, consents,
# agreements, acknowledgements, authorisations. None of these is ever auto-ticked - and
# neither is a checkbox that matches nothing, because a box we cannot classify is unsafe
# too. So this list changes no decision; it names *why* a box was left for the user.
masters_terms = ['master', 'masters', "master's", 'ms', 'm.s.', 'msc', 'm.sc.', 'graduate degree']
clearance_terms = ['polygraph', 'clearance', 'secret', 'top secret', 'ts/sci', 'sci']
attestation_terms = ['certify', 'certifies', 'certification', 'attest', 'attestation',
                     'consent', 'consents', 'agree', 'agreement', 'terms', 'conditions',
                     'policy', 'acknowledge', 'acknowledgement', 'acknowledgment',
                     'authorize', 'authorise', 'authorization', 'authorisation',
                     'background check', 'drug test', 'drug screen', 'drug screening',
                     'accurate', 'accuracy', 'true and complete', 'eligible', 'eligibility',
                     'citizen', 'citizenship', 'clearance', 'i understand', 'i confirm']

# `years_of_experience` is a TOTAL, so it only answers a question that asks for the total.
total_experience_terms = ['years of experience', 'years experience', 'work experience',
                          'working experience', 'professional experience', 'total experience',
                          'overall experience', 'industry experience', 'years of work',
                          'technical experience', 'years of technical', 'engineering experience']
# ...and not when that question is narrowed to one skill: "years of Kubernetes experience",
# "years of experience IN Kubernetes", "experience WITH Python", "how many years USING AWS".
skill_qualifier_terms = ['in', 'with', 'using', 'on']

def work_authorization_answer(label: str) -> str | None:
    '''
    The configured answer for a visa / authorization / citizenship question, else `None`.
    Three distinct questions, and a work-visa holder answers them differently:
      "will you require sponsorship / a new or transferred visa" -> `require_visa`      Yes
      "are you legally authorized to work here"                  -> `legally_authorized` Yes
      "what is your citizenship status"                          -> `us_citizenship`     a status
    Order matters. Sponsorship first: "sponsor a new U.S. work visa or work authorization"
    is a sponsorship question, not an authorization one. Authorization before citizenship:
    "are you a citizen or otherwise legally authorized to work" is a Yes/No question.
    '''
    if find_bad_word(label, visa_terms): return require_visa
    if find_bad_word(label, authorization_terms): return legally_authorized
    if find_bad_word(label, citizenship_terms): return us_citizenship
    return None


def match_answer_to_option(answer: str | None, option_texts: list[str]) -> int | None:
    '''
    Index of the option that honestly carries `answer`, else `None`. One mapper, called by
    both the `<select>` and the radio branch of `answer_questions`, so a fix lands in both.

    Whole words only, in both directions. `'no' in lower_answer` fired on "**No**n-citizen
    allowed to work..." and answered "are you legally authorized to work" with "No";
    `low_phrase in low_option` then let the option "No" match nearly any text. Same bug
    class as `'state'` in "United States" and `'java'` in "JavaScript": same fix,
    `find_bad_word`. `None` means no honest match - the caller must leave the control
    alone, never fall back to the first option.
    '''
    if not answer: return None
    want_negative = None            # None = the answer has no Yes/No polarity
    if find_bad_word(answer, decline_terms):
        candidate_phrases = ["Decline", "not wish", "don't wish", "Prefer not", "not want"]
    elif find_bad_word(answer, ['yes']):
        candidate_phrases = ["Yes", "Agree", "I do", "I have"]
        want_negative = False
    elif find_bad_word(answer, ['no']):
        candidate_phrases = ["No", "Disagree", "I don't", "I do not"]
        want_negative = True
    else:
        candidate_phrases = [answer, answer.lower(), answer.upper(),
                             ''.join(ch for ch in answer if ch.isalnum())]
    for phrase in candidate_phrases:
        for i, option in enumerate(option_texts):
            if not (find_bad_word(option, [phrase]) or find_bad_word(phrase, [option])):
                continue
            # A Yes must never land on a negated option and vice versa:
            # "I do" is a whole-word prefix of "I do not wish to answer".
            if want_negative is not None and want_negative != (find_bad_word(option, negation_terms) is not None):
                continue
            return i
    return None


# Function to check for Blacklisted words in About Company
def check_blacklist(
    rejected_jobs: set,
    job_id: str,
    company: str,
    blacklisted_companies: set,
) -> tuple[set, set, WebElement | None]:
    try:
        jobs_top_card = try_find_by_classes(
            driver,
            [
                "job-details-jobs-unified-top-card__primary-description-container",
                "job-details-jobs-unified-top-card__primary-description",
                "jobs-unified-top-card__primary-description",
                "jobs-details__main-content",
            ],
        )
    except ValueError:
        jobs_top_card = None

    about_company_elements = driver.find_elements(By.CLASS_NAME, "jobs-company__box")
    about_company_element = pick_first_displayed(about_company_elements)
    about_company = ""
    if about_company_element:
        try:
            scroll_to_view(driver, about_company_element)
            about_company = about_company_element.text
        except StaleElementReferenceException:
            logger.info("Company details changed while reading %s; checking its company name only.", company)

    if about_company:
        skip_checking = any(word.lower() in about_company.lower() for word in about_company_good_words)
        if skip_checking:
            print_lg("Found a configured company exception; skipped checking blacklist words.")
        else:
            word = find_bad_word(about_company, about_company_bad_words)
            if word:
                rejected_jobs.add(job_id)
                blacklisted_companies.add(company)
                raise BlacklistedCompanyError(f'\n"{about_company}"\n\nContains "{word}".')
    else:
        word = find_bad_word(company, about_company_bad_words)
        if word:
            rejected_jobs.add(job_id)
            blacklisted_companies.add(company)
            raise BlacklistedCompanyError(f'Company name "{company}" contains "{word}".')

    buffer(click_gap)
    if jobs_top_card:
        scroll_to_view(driver, jobs_top_card)
    return rejected_jobs, blacklisted_companies, jobs_top_card



# Function to extract years of experience required from About Job
def extract_years_of_experience(text: str) -> int:
    matches = list(re_experience.finditer(text))
    word_year_matches = list(re.finditer(
        r'\b(?:more than|over|at least|minimum of|a minimum of)\s+(?:a|one)\s+year\b',
        text,
        re.IGNORECASE,
    ))
    relevant_word_years = []
    for match in word_year_matches:
        context = text[max(0, match.start() - 40):match.end() + 100]
        if re.search(r'\bexperience\b', context, re.IGNORECASE):
            relevant_word_years.append(1)

    if not matches and not relevant_word_years:
        print_lg(f'\n{text}\n\nCouldn\'t find experience requirement in About the Job!')
        return 0

    experience_matches = []
    for match in matches:
        sentence = next(
            (part for part in re.finditer(r'[^.!?\n]+', text)
             if part.start() <= match.start() < part.end()),
            None,
        )
        if sentence:
            relative_start = match.start() - sentence.start()
            context = sentence.group()[
                max(0, relative_start - 40):
                relative_start + len(match.group()) + 60
            ]
            if re.search(r'\bexperience\b', context, re.IGNORECASE):
                experience_matches.append(match)

    relevant_matches = experience_matches if experience_matches or relevant_word_years else matches
    years = [int(match.group(1)) for match in relevant_matches if int(match.group(1)) <= 12]
    years.extend(relevant_word_years)
    return max(years, default=0)


def expand_job_description() -> None:
    if driver is None:
        return

    more_xpath = "//*[contains(@class,'jobs-description')]//span[normalize-space(.)='more']"
    for more in driver.find_elements(By.XPATH, more_xpath):
        try:
            if not more.is_displayed():
                continue
            if driver is not None and hasattr(driver, "execute_script"):
                scroll_to_view(driver, more)
            more.click()
            buffer(click_gap)
            return
        except StaleElementReferenceException:
            continue
        except (ElementClickInterceptedException, ElementNotInteractableException) as e:
            logger.warning("Could not expand the job description (%s).", type(e).__name__)


def read_job_description_text() -> str:
    expand_job_description()

    for class_name in (
        "jobs-description-content__text",
        "jobs-description__content",
        "jobs-box__html-content",
    ):
        try:
            description_element = find_by_class(driver, class_name, 1)
            if driver is not None and hasattr(driver, "execute_script"):
                scroll_to_view(driver, description_element)
            description = description_element.text.strip()
        except (NoSuchElementException, TimeoutException, StaleElementReferenceException):
            continue
        if description:
            return description

    try:
        heading = wait_for_displayed(
            driver,
            "//*[normalize-space(.)='About the job']/following-sibling::*[1]",
            2,
        )
        description = heading.text.strip()
        if description and description.casefold() != "about the job":
            return description
    except (NoSuchElementException, TimeoutException, StaleElementReferenceException):
        pass

    raise NoSuchElementException("LinkedIn's job description content was not found.")



def get_job_description(
) -> tuple[
    str | Literal['Unknown'],
    int | Literal['Unknown'],
    bool,
    str | None,
    str | None
    ]:
    '''
    # Job Description
    Function to extract job description from About the Job.
    ### Returns:
    - `jobDescription: str | 'Unknown'`
    - `experience_required: int | 'Unknown'`
    - `skip: bool`
    - `skipReason: str | None`
    - `skipMessage: str | None`
    '''
    # Initialise every return value before the try, so an early failure (e.g. the
    # description element not being found) can never leave them unbound.
    jobDescription = "Unknown"
    experience_required = "Unknown"
    skip = False
    skipReason = None
    skipMessage = None
    try:
        found_masters = 0
        jobDescription = read_job_description_text()
        jobDescriptionLow = jobDescription.lower()
        bad_word = find_bad_word(jobDescription, bad_words)
        if bad_word:
            skipMessage = f'\n{jobDescription}\n\nContains bad word "{bad_word}". Skipping this job!\n'
            skipReason = "Found a Bad Word in About Job"
            skip = True
        # Sponsorship, tier 1: only what THIS posting says. Offers are checked FIRST and an
        # offer always wins, because real postings say both - "we do not require you to have
        # sponsorship ... we will sponsor H-1B transfers" is an offer, not a refusal. Whole
        # phrases via find_bad_word, so "sponsorship of our annual conference" is not one
        # either. Silence means APPLY by default: silence is not a refusal, and most postings
        # are silent. That is a default, not a law - this bot is built to run until LinkedIn's
        # daily Easy Apply cap fires (dailyEasyApplyLimitReached), so applications are
        # RATIONED: a wrong apply costs a slot, a wrong skip costs a slot's worth of chance.
        # Both errors are the same currency, which is why the third state is a user setting
        # and not a hardcoded choice - see skip_jobs_without_sponsorship. It stays OFF by
        # default because recall is worst for the seed/Series-A companies most likely to be
        # silent yet sponsor.
        # ponytail: JD text only. Whether the EMPLOYER has ever sponsored (tier 2, the DOL
        # LCA index) is deliberately not built here - absence from that data is not evidence.
        if (not skip and require_visa == "Yes" and skip_non_sponsoring_jobs
                and not find_bad_word(jobDescription, sponsorship_offered_phrases)):
            no_sponsorship = find_bad_word(jobDescription, sponsorship_unavailable_phrases)
            if no_sponsorship:
                skipMessage = f'\n{jobDescription}\n\nSays "{no_sponsorship}" and offers no sponsorship. Skipping this job!\n'
                skipReason = f'Job description excludes visa sponsorship ("{no_sponsorship}")'
                skip = True
            elif skip_jobs_without_sponsorship:
                skipMessage = f'\n{jobDescription}\n\nSays nothing either way about sponsorship. Skipping this job (strict mode)!\n'
                skipReason = "Job description is silent on visa sponsorship (not a refusal)"
                skip = True
        # Whole words: substring 'clearance' matched "clearance sale" and 'secret' matched
        # "secretary", skipping jobs that had nothing to do with a clearance. Same bug class
        # find_bad_word() was written for.
        if not skip and security_clearance == False and find_bad_word(jobDescriptionLow, clearance_terms):
            skipMessage = f'\n{jobDescription}\n\nFound "Clearance" or "Polygraph". Skipping this job!\n'
            skipReason = "Asking for Security clearance"
            skip = True
        if not skip:
            if did_masters and find_bad_word(jobDescriptionLow, masters_terms):
                print_lg(f'Found the word "master" in \n{jobDescription}')
                found_masters = 2
            experience_required = extract_years_of_experience(jobDescription)
            if current_experience > -1 and experience_required > current_experience + found_masters:
                skipMessage = f'\n{jobDescription}\n\nExperience required {experience_required} > Current Experience {current_experience + found_masters}. Skipping this job!\n'
                skipReason = "Required experience is high"
                skip = True
    except Exception as e:
        if jobDescription == "Unknown":
            # We never read the description, so the bad words, security clearance and
            # experience filters never ran. Skip instead of applying to an unread job.
            logger.warning("Unable to extract job description! %s", e)
            skipReason = "Unable to read the job description"
            skipMessage = f'\nCouldn\'t read the job description, so none of the skip filters could run. Skipping this job!\n{e}\n'
            skip = True
        else:
            experience_required = "Error in extraction"
            logger.warning("Unable to extract years of experience required! %s", e)
    return jobDescription, experience_required, skip, skipReason, skipMessage
        


# Function to upload resume
def upload_resume(modal: WebElement, resume: str) -> tuple[bool, str]:
    try:
        modal.find_element(By.NAME, "file").send_keys(os.path.abspath(resume))
        return True, os.path.basename(default_resume_path)
    except: return False, "Previous resume"

# Function to answer common questions for Easy Apply
def answer_common_questions(label: str, answer: str | None) -> str | None:
    auth_answer = work_authorization_answer(label)
    return auth_answer if auth_answer is not None else answer


def log_easy_apply_field(step_number: int, label: str, field_type: str, status: str) -> None:
    '''Record field processing without writing personal answer values to the activity log.'''
    safe_label = " ".join(str(label).split()) or "Unknown"
    print_lg(
        f'Easy Apply step {step_number}: {field_type} "{safe_label}" - {status}. '
        "Answer values omitted for privacy."
    )


def read_control_attribute(control: WebElement, name: str) -> str:
    for getter_name in ("get_dom_attribute", "get_attribute"):
        getter = getattr(control, getter_name, None)
        if callable(getter):
            value = getter(name)
            if value:
                return value
    return ""


def form_question_label(question: WebElement, control_xpath: str) -> str:
    '''Read a question label from a control's accessible name before legacy label markup.'''
    control = try_xp(question, control_xpath, False)
    if control:
        for attribute in ("aria-label", "placeholder"):
            value = read_control_attribute(control, attribute)
            if value and value.strip():
                return value.strip().rstrip("* ").strip()
        try:
            control_id = read_control_attribute(control, "id")
            if control_id:
                labelled_by = try_xp(
                    question,
                    f".//label[@for='{control_id}']",
                    False,
                )
                if labelled_by and labelled_by.text.strip():
                    return labelled_by.text.strip().rstrip("* ").strip()
        except StaleElementReferenceException:
            pass

    label = try_xp(question, ".//label[@for]", False)
    if label and label.text.strip():
        return label.text.strip().rstrip("* ").strip()
    try:
        legacy_label = question.find_element(By.TAG_NAME, "label")
        try:
            legacy_label = legacy_label.find_element(By.TAG_NAME, "span")
        except NoSuchElementException:
            pass
        if legacy_label.text.strip():
            return legacy_label.text.strip().rstrip("* ").strip()
    except NoSuchElementException:
        pass
    prompt = try_xp(question, ".//p[1]", False)
    if prompt and prompt.text.strip():
        return prompt.text.strip().rstrip("* ").strip()
    return "Unknown"


# Function to answer the questions for Easy Apply
def answer_questions(
    modal: WebElement,
    questions_list: set,
    work_location: str,
    job_description: str | None = None,
    step_number: int = 1,
    log_activity: bool = True,
    allow_ai: bool = True,
) -> set:
    # Get all questions from the page
     
    # The container class churns (it is `fb-dash-form-element` today, paired with a random
    # class). `data-test-form-element` is the attribute that has survived every restyle.
    all_questions = modal.find_elements(By.XPATH, ".//div[@data-test-form-element]")
    custom_controls = modal.find_elements(
        By.XPATH,
        ".//input[@aria-label and (@type='text' or @type='number' or @type='tel') "
        "and not(ancestor::div[@data-test-form-element])] | "
        ".//textarea[@aria-label and not(ancestor::div[@data-test-form-element])] | "
        ".//select[@aria-label and not(ancestor::div[@data-test-form-element])]",
    )
    for control in custom_controls:
        try:
            all_questions.append(control.find_element(By.XPATH, "ancestor::div[1]"))
        except (NoSuchElementException, StaleElementReferenceException):
            continue
    # Per-pass, not cumulative: the caller compares consecutive passes to spot a stall.
    unanswered_questions.clear()
    if log_activity:
        print_lg(f"Easy Apply step {step_number}: reviewing {len(all_questions)} form field(s).")
    def record_field(label: str, field_type: str, status: str) -> None:
        if log_activity:
            log_easy_apply_field(step_number, label, field_type, status)
    # all_list_questions = modal.find_elements(By.XPATH, ".//div[@data-test-text-entity-list-form-component]")
    # all_single_line_questions = modal.find_elements(By.XPATH, ".//div[@data-test-single-line-text-form-component]")
    # all_questions = all_questions + all_list_questions + all_single_line_questions

    for Question in all_questions:
        # Only the typeahead text inputs need the follow-up ARROW_DOWN + ENTER. It used to be
        # set inside the text branch alone and read from the textarea branch, so any form with
        # a textarea and no earlier text input died with UnboundLocalError.
        do_actions = False
        # Check if it's a select Question
        select = try_xp(Question, ".//select", False)
        if select:
            label_org = form_question_label(Question, ".//select")
            # No default answer. `answer = 'Yes'` here meant an unclassified dropdown -
            # "Do you have an active security clearance?" - was answered Yes and submitted,
            # the same defect already removed from the radio branch below.
            answer = None
            label = label_org.lower()
            select = Select(select)
            selected_option = select.first_selected_option.text
            optionsText = []
            optionsText = [option.text for option in select.options]
            options = "".join([f' "{option}",' for option in optionsText])
            prev_answer = selected_option
            bot_selected_option = False
            if overwrite_previous_answers or selected_option == "Select an option":
                # Pick a sensible answer for the dropdown from the question label.
                # Whole words only, and work authorization first: "Are you currently legally
                # authorized to work in the United States?" contains "state" and used to be
                # answered with the state of residence.
                auth_answer = work_authorization_answer(label)
                if auth_answer is not None:
                    answer = auth_answer
                elif is_phone_country_code_label(label):
                    answer = phone_country_code
                elif label_has(label, 'email', 'phone'):
                    answer = prev_answer
                elif label_has(label, 'gender', 'sex', 'sexual orientation'):
                    answer = gender
                elif label_has(label, 'disability'):
                    answer = disability_status
                elif label_has(label, 'proficiency'):
                    answer = 'Professional'
                elif is_total_months_experience_label(label):
                    answer = str(additional_months_of_experience).strip() or None
                elif label_has(label, 'experience', 'years') and find_bad_word(label, total_experience_terms) and not find_bad_word(label, skill_qualifier_terms):
                    answer = years_of_experience
                elif label_has(label, 'location', 'city', 'state', 'country'):
                    if label_has(label, 'country'):
                        answer = country
                    elif label_has(label, 'state'):
                        answer = state
                    elif label_has(label, 'city'):
                        answer = current_city if current_city else work_location
                    else:
                        answer = work_location
                else:
                    answer = answer_common_questions(label, answer)
                try:
                    if answer is None: raise NoSuchElementException(label_org)
                    select.select_by_visible_text(answer)
                    bot_selected_option = True
                except NoSuchElementException:
                    # The exact text isn't an option; map our answer onto the nearest option.
                    matched = match_answer_to_option(answer, optionsText)
                    if matched is not None:
                        select.select_by_visible_text(optionsText[matched])
                        answer = optionsText[matched]
                        bot_selected_option = True
                    else:
                        # Never guess: a random pick gets submitted as a real answer. Leave the
                        # dropdown alone so LinkedIn blocks Next and the failed-question path
                        # (pause_at_failed_question, else a failed application) takes over.
                        if log_activity:
                            print_lg(f'No configured option matched for "{label_org}". Leaving it unanswered instead of guessing.')
                        answer = prev_answer
                        randomly_answered_questions.add((f'{label_org} [ {options} ]', "select"))
                        unanswered_questions.add(f'{label_org} [ {options} ]')
            else: answer = prev_answer
            final_option = select.first_selected_option.text
            if bot_selected_option and final_option == answer:
                status = "bot selected an answer and the selected option was verified"
            elif f'{label_org} [ {options} ]' in unanswered_questions or final_option == "Select an option":
                unanswered_questions.add(f'{label_org} [ {options} ]')
                status = "no profile/config answer matched; user input needed"
            elif not overwrite_previous_answers and prev_answer:
                status = "prefilled value present and retained; correctness not independently validated"
            elif bot_selected_option:
                status = "bot selected an answer, but selected-option verification did not match"
            else:
                status = "existing value retained; no replacement answer was available"
            record_field(label_org, "dropdown", status)
            questions_list.add((f'{label_org} [ {options} ]', answer, "select", prev_answer))
            continue
        
        # Check if it's a radio Question
        radio = try_xp(Question, './/fieldset[@data-test-form-builder-radio-button-form-component="true"]', False)
        if radio:
            prev_answer = None
            label = try_xp(radio, './/span[@data-test-form-builder-radio-button-form-component__title]', False)
            try: label = find_by_class(label, "visually-hidden", 2.0)
            except: pass
            field_label = label.text if label else "Unknown"
            label_org = field_label
            # No default answer. `answer = 'Yes'` here meant an unclassified label - "Do you
            # have an active security clearance?", "Are you a US citizen?" - was submitted as
            # a Yes on a real application.
            answer = None
            label = label_org.lower()

            label_org += ' [ '
            options = radio.find_elements(By.TAG_NAME, 'input')
            options_labels = []
            option_texts = []       # visible label text only: the "<value>" suffix is a urn
            
            for option in options:
                id = option.get_attribute("id")
                option_label = try_xp(radio, f'.//label[@for="{id}"]', False)
                option_texts.append(option_label.text if option_label else "")
                options_labels.append( f'"{option_label.text if option_label else "Unknown"}"<{option.get_attribute("value")}>' ) # Saving option as "label <value>"
                if option.is_selected(): prev_answer = options_labels[-1]
                label_org += f' {options_labels[-1]},'

            bot_selected_option = False
            expected_option = None
            if overwrite_previous_answers or prev_answer is None:
                auth_answer = work_authorization_answer(label)
                if auth_answer is not None: answer = auth_answer
                elif label_has(label, 'veteran', 'protected'): answer = veteran_status
                elif label_has(label, 'disability', 'handicapped'): 
                    answer = disability_status
                else: answer = answer_common_questions(label,answer)
                foundOption = try_xp(radio, f".//label[normalize-space()='{answer}']", False) if answer else False
                if foundOption: 
                    actions.move_to_element(foundOption).click().perform()
                    bot_selected_option = True
                    expected_option = foundOption.text.strip()
                else:
                    matched = match_answer_to_option(answer, option_texts)
                    if matched is None:
                        # Never guess: `options[0]` clicked whatever LinkedIn rendered first
                        # and submitted it as a real answer - the radio twin of the
                        # `select_by_index(randint(...))` that was removed from the dropdown.
                        # Leave the group untouched so the stall guard skips the job.
                        if log_activity:
                            print_lg(f'No configured option matched for "{field_label}". Leaving it unanswered instead of guessing.')
                        answer = prev_answer
                        randomly_answered_questions.add((f'{label_org} ]',"radio"))
                        unanswered_questions.add(f'{label_org} ]')
                    else:
                        actions.move_to_element(options[matched]).click().perform()
                        answer = options_labels[matched]
                        bot_selected_option = True
                        expected_option = option_texts[matched]
            else: answer = prev_answer
            selected_options = [
                option_texts[index]
                for index, option in enumerate(options)
                if option.is_selected()
            ]
            if bot_selected_option and expected_option in selected_options:
                status = "bot selected an answer and the selected option was verified"
            elif any(field_label in item for item in unanswered_questions):
                status = "no profile/config answer matched; user input needed"
            elif not overwrite_previous_answers and prev_answer is not None:
                status = "prefilled value present and retained; correctness not independently validated"
            elif bot_selected_option:
                status = "bot selected an answer, but selected-option verification did not match"
            else:
                status = "unanswered; left unchanged"
            record_field(field_label, "radio group", status)
            questions_list.add((label_org+" ]", answer, "radio", prev_answer))
            continue
        
        # Check if it's a text question
        text_xpath = ".//input[@type='text']"
        text = try_xp(Question, text_xpath, False)
        if not text:
            text_xpath = ".//input[@type='tel']"
            text = try_xp(Question, text_xpath, False)
        if not text:
            text_xpath = ".//input[@type='number']"
            text = try_xp(Question, text_xpath, False)
        if text: 
            label_org = form_question_label(Question, text_xpath)
            answer = "" # years_of_experience
            label = label_org.lower()

            prev_answer = text.get_attribute("value")
            if not prev_answer or overwrite_previous_answers:
                auth_answer = work_authorization_answer(label)
                if auth_answer is not None: answer = auth_answer
                elif is_total_months_experience_label(label):
                    answer = str(additional_months_of_experience).strip()
                elif label_has(label, 'experience', 'years'):
                    # Only the total. "How many years of Kubernetes experience do you have?"
                    # and "...experience with Python?" ask about ONE skill, and the user's
                    # total is a false answer to those - leave them for config/questions.py.
                    if find_bad_word(label, total_experience_terms) and not find_bad_word(label, skill_qualifier_terms):
                        answer = years_of_experience
                elif is_phone_country_code_label(label): answer = phone_country_code
                elif label_has(label, 'phone', 'mobile'): answer = phone_number
                elif label_has(label, 'street'): answer = street
                elif label_has(label, 'email'):
                    # "Email address" contains the whole word "address", so without this guard it
                    # falls through below and types the user's CITY into the email box. There is no
                    # email value in config/personals.py, so leave it for LinkedIn's own prefill
                    # rather than guessing. ponytail: add `email` to personals.py to answer it.
                    if log_activity:
                        print_lg(f'No configured answer for the email question "{label_org}". Leaving LinkedIn\'s own value in place.')
                elif label_has(label, 'zip', 'zipcode', 'postal', 'postcode', 'postal code'):
                    answer = zipcode
                elif label_has(label, 'country'):
                    answer = country
                elif label_has(label, 'state', 'province'):
                    answer = state
                elif label_has(label, 'city', 'town', 'location'):
                    answer = current_city if current_city else work_location
                    do_actions = True
                elif label_has(label, 'address'):
                    answer = street
                elif label_has(label, 'signature'): answer = full_name # 'signature' in label or 'legal name' in label or 'your name' in label or 'full name' in label: answer = full_name     # What if question is 'name of the city or university you attend, name of referral etc?'
                elif label_has(label, 'name', 'surname'):
                    if label_has(label, 'full'): answer = full_name
                    elif label_has(label, 'first') and not label_has(label, 'last'): answer = first_name
                    elif label_has(label, 'middle') and not label_has(label, 'last'): answer = middle_name
                    elif label_has(label, 'last', 'surname') and not label_has(label, 'first'): answer = last_name
                    elif label_has(label, 'employer'): answer = recent_employer
                    else: answer = full_name
                elif label_has(label, 'notice'):
                    if label_has(label, 'month', 'months', 'monthly'):
                        answer = notice_period_months
                    elif label_has(label, 'week', 'weeks', 'weekly'):
                        answer = notice_period_weeks
                    else: answer = notice_period
                elif label_has(label, 'salary', 'compensation', 'ctc', 'pay'): 
                    if label_has(label, 'current', 'present'):
                        if label_has(label, 'month', 'months', 'monthly'):
                            answer = current_ctc_monthly
                        elif label_has(label, 'lakh', 'lakhs'):
                            answer = current_ctc_lakhs
                        else:
                            answer = current_ctc
                    else:
                        if label_has(label, 'month', 'months', 'monthly'):
                            answer = desired_salary_monthly
                        elif label_has(label, 'lakh', 'lakhs'):
                            answer = desired_salary_lakhs
                        else:
                            answer = desired_salary
                elif label_has(label, 'linkedin'): answer = linkedIn
                elif label_has(label, 'website', 'blog', 'portfolio', 'link', 'links'): answer = website
                elif label_has(label, 'scale of 1-10'): answer = confidence_level
                elif label_has(label, 'headline'): answer = linkedin_headline
                elif label_has(label, 'hear', 'heard', 'come across') and label_has(label, 'this') and label_has(label, 'job', 'position'): answer = "https://github.com/GodsScion/Auto_job_applier_linkedIn"
                else: answer = answer_common_questions(label,answer)
                if answer == "":
                    ai_answer = ""
                    if (allow_ai and use_AI and aiClient
                            and not is_total_months_experience_label(label)):
                        try:
                            ai_answer = answer_question(aiClient, label_org, question_type="text", job_description=job_description, user_information_all=user_information_all)
                        except Exception as e:
                            logger.warning("Failed to get AI answer! %s", e)
                    if ai_answer and isinstance(ai_answer, str) and ai_answer.strip():
                        answer = ai_answer.strip()
                        print_lg(f'AI provided an answer for "{label_org}".')
                    else:
                        # Leave it empty. It used to fall back to `years_of_experience`, so
                        # "How many years of Kubernetes?", "What is your expected salary?"
                        # and "How many people did you manage?" were all submitted as the
                        # user's total years of experience - wrong data on a real
                        # application. Report it and let the stall guard skip the job.
                        if log_activity:
                            print_lg(f'No profile/config answer matched for "{label_org}". User input is needed.')
                        randomly_answered_questions.add((label_org, "text"))
                        unanswered_questions.add(label_org)
            if answer:
                text.clear()
                human_type(text, answer)
                if do_actions and actions is not None:
                    sleep(2)
                    actions.send_keys(Keys.ARROW_DOWN)
                    actions.send_keys(Keys.ENTER).perform()
                final_value = text.get_attribute("value") or ""
                is_invalid = text.get_attribute("aria-invalid") == "true"
                if final_value == str(answer) and not is_invalid:
                    status = "bot filled an answer and the field value was verified"
                elif final_value:
                    unanswered_questions.add(label_org)
                    status = "bot filled an answer, but the field is invalid or differs from the requested value"
                else:
                    unanswered_questions.add(label_org)
                    status = "bot attempted to fill an answer, but the field remains empty"
            elif prev_answer:
                final_value = text.get_attribute("value") or prev_answer
                if text.get_attribute("aria-invalid") == "true":
                    unanswered_questions.add(label_org)
                    status = "prefilled value is marked invalid; user input needed"
                else:
                    unanswered_questions.discard(label_org)
                    status = "prefilled value present and retained; correctness not independently validated"
            else:
                final_value = text.get_attribute("value") or ""
                if not final_value:
                    unanswered_questions.add(label_org)
                status = "no profile/config answer matched; user input needed"
            record_field(label_org, "text field", status)
            questions_list.add((label, final_value, "text", prev_answer))
            continue

        # Check if it's a textarea question
        text_area = try_xp(Question, ".//textarea", False)
        if text_area:
            label_org = form_question_label(Question, ".//textarea")
            label = label_org.lower()
            answer = ""
            prev_answer = text_area.get_attribute("value")
            if not prev_answer or overwrite_previous_answers:
                if label_has(label, 'summary'): answer = linkedin_summary
                elif label_has(label, 'cover'): answer = cover_letter
                if answer == "":
                    ai_answer = ""
                    if allow_ai and use_AI and aiClient:
                        try:
                            ai_answer = answer_question(aiClient, label_org, question_type="textarea", job_description=job_description, user_information_all=user_information_all)
                        except Exception as e:
                            logger.warning("Failed to get AI answer! %s", e)
                    if ai_answer and isinstance(ai_answer, str) and ai_answer.strip():
                        answer = ai_answer.strip()
                        print_lg(f'AI provided an answer for "{label_org}".')
                    else:
                        randomly_answered_questions.add((label_org, "textarea"))
                        unanswered_questions.add(label_org)
            if answer:
                text_area.clear()
                human_type(text_area, answer)
                final_value = text_area.get_attribute("value") or ""
                is_invalid = text_area.get_attribute("aria-invalid") == "true"
                if final_value == str(answer) and not is_invalid:
                    status = "bot filled an answer and the field value was verified"
                elif final_value:
                    unanswered_questions.add(label_org)
                    status = "bot filled an answer, but the field is invalid or differs from the requested value"
                else:
                    unanswered_questions.add(label_org)
                    status = "bot attempted to fill an answer, but the field remains empty"
            elif prev_answer:
                final_value = text_area.get_attribute("value") or prev_answer
                if text_area.get_attribute("aria-invalid") == "true":
                    unanswered_questions.add(label_org)
                    status = "prefilled value is marked invalid; user input needed"
                else:
                    unanswered_questions.discard(label_org)
                    status = "prefilled value present and retained; correctness not independently validated"
            else:
                final_value = text_area.get_attribute("value") or ""
                if not final_value:
                    unanswered_questions.add(label_org)
                status = "no profile/config answer matched; user input needed"
            record_field(label_org, "textarea", status)
            questions_list.add((label, final_value, "textarea", prev_answer))
            continue

        # Check if it's a checkbox question
        checkbox = try_xp(Question, ".//input[@type='checkbox']", False)
        if checkbox:
            # The "Follow <company>" box is the one benign checkbox on this form, and
            # `follow_company()` already drives it from `follow_companies`. Ticking it here
            # too would fight that setting, so leave it to its one owner.
            if checkbox.get_attribute("id") == "follow-company-checkbox": continue
            label = try_xp(Question, ".//span[@class='visually-hidden']", False)
            label_org = label.text if label else "Unknown"
            label = label_org.lower()
            answer = try_xp(Question, ".//label[@for]", False)  # Sometimes multiple checkboxes are given for 1 question, Not accounted for that yet
            answer = answer.text if answer else "Unknown"
            prev_answer = checkbox.is_selected()
            checked = prev_answer
            if not prev_answer:
                # Never tick a box just because it is there. Every unticked checkbox used to
                # be clicked, which silently agreed to whatever it said: "I certify I am a
                # U.S. citizen", "I consent to a background check", "I agree to the terms".
                # An attestation has no honest default and the rest cannot be classified, so
                # both are left alone and reported, exactly like the radio branch.
                term = find_bad_word(f'{label_org} {answer}', attestation_terms)
                blocked = f'{label_org} ([ ] {answer})'
                print_lg('Not ticking "{}": it {}. Tick it yourself, it is not something to guess.'.format(
                    blocked, f'is an attestation or consent ("{term}")' if term else 'cannot be classified'))
                randomly_answered_questions.add((blocked, "checkbox"))
                unanswered_questions.add(blocked)
                status = "unchecked; left unchanged for safety and requires review"
            else:
                status = "already checked and retained; correctness not independently validated"
            record_field(label_org, "checkbox", status)
            questions_list.add((f'{label} ([X] {answer})', checked, "checkbox", prev_answer))
            continue

    if log_activity:
        print_lg(
            f"Easy Apply step {step_number}: inspected {len(all_questions)} field(s); "
            f"{len(unanswered_questions)} unanswered field(s)."
        )

    # Select todays date. Scoped to the modal: on `driver` this clicked any date picker
    # anywhere on the page. It does mean to click, so click stays True here.
    try_xp(modal, ".//button[contains(@aria-label, 'This is today')]")

    # Collect important skills
    # if 'do you have' in label and 'experience' in label and ' in ' in label -> Get word (skill) after ' in ' from label
    # if 'how many years of experience do you have in ' in label -> Get word (skill) after ' in '

    return questions_list




# The apply button, Easy Apply or external. `id` is stable and semantic; the class is the
# fallback for older renders. Never the design-system size token (artdeco-button--<n>).
apply_button_xpath = "//button[@id='jobs-apply-button-id' or contains(@class,'jobs-apply-button')]"
external_apply_control_xpath = (
    "//*[self::a or self::button]["
    "contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), "
    "'apply on company website') or "
    "(self::a and contains(@href, '/safety/go/') and @target='_blank')]"
)
external_apply_xpath = (
    f"{external_apply_control_xpath} | "
    "//button[@id='jobs-apply-button-id' or contains(@class,'jobs-apply-button')]"
)

share_profile_continue_xpath = (
    "//a[contains(@href, '/safety/go/') and .//span[normalize-space()='Continue']]"
)


def handle_share_profile_prompt() -> bool:
    '''Set LinkedIn's optional profile-sharing toggle and continue from its prompt.'''
    try:
        continue_link = wait_for_displayed(driver, share_profile_continue_xpath, 2)
    except TimeoutException:
        return False

    try:
        prompt_container = continue_link.find_element(
            By.XPATH,
            "./ancestor::*[.//input[@role='switch']][1]",
        )
    except NoSuchElementException:
        prompt_container = driver

    switches = prompt_container.find_elements(
        By.XPATH,
        ".//input[@role='switch' and @aria-label='Tap to toggle setting']",
    )
    if switches:
        profile_switch = switches[0]
        desired_state = bool(share_profile_on_external_apply)
        current_state = profile_switch.is_selected()
        if current_state != desired_state:
            switch_track = profile_switch.find_element(
                By.XPATH, "following-sibling::span[1]"
            )
            scroll_to_view(driver, switch_track)
            switch_track.click()
            WebDriverWait(driver, 3).until(
                lambda _driver: profile_switch.is_selected() == desired_state
            )
        print_lg(
            "LinkedIn profile sharing is "
            + ("on" if desired_state else "off")
            + " for this external application."
        )
    elif not share_profile_on_external_apply:
        raise NoSuchElementException(
            "LinkedIn showed the profile-sharing prompt, but its toggle was not found; "
            "not continuing with profile sharing enabled."
        )

    continue_link = wait_for_displayed(driver, share_profile_continue_xpath, 5)
    scroll_to_view(driver, continue_link)
    continue_link.click()
    return True


def external_apply(pagination_element: WebElement, job_id: str, job_link: str, resume: str, date_listed, application_link: str, screenshot_name: str) -> tuple[bool, str, int]:
    '''
    Function to open new tab and save external job application links
    '''
    global tabs_count, dailyEasyApplyLimitReached, skip_count
    if easy_apply_only:
        try:
            if "exceeded the daily application limit" in driver.find_element(By.CLASS_NAME, "artdeco-inline-feedback__message").text: dailyEasyApplyLimitReached = True
        except: pass
        print_lg("Not an Easy Apply job (easy_apply_only is on), skipping it.")
        if pagination_element != None:
            # Count it. This used to return before touching any counter, so a run where
            # Easy Apply detection was broken summarised as 0/0/0/0 - "it found no jobs".
            skip_count += 1
            return True, application_link, tabs_count
    try:
        existing_windows = set(driver.window_handles)
        current_url = driver.current_url
        try:
            external_link = wait_for_displayed(driver, external_apply_control_xpath, 5)
        except TimeoutException:
            external_link = wait_for_displayed(driver, apply_button_xpath, 5)
        scroll_to_view(driver, external_link)
        try:
            external_link.click()
        except (ElementClickInterceptedException, ElementNotInteractableException):
            logger.info("Normal click on external Apply link failed; retrying the visible link with a browser click.")
            driver.execute_script("arguments[0].click();", external_link)

        handle_share_profile_prompt()

        def external_destination_opened(current_driver):
            new_window = next(
                (handle for handle in current_driver.window_handles if handle not in existing_windows),
                None,
            )
            if new_window:
                return new_window
            if current_driver.current_url != current_url:
                return current_driver.current_window_handle
            return False

        external_window = WebDriverWait(driver, 8).until(external_destination_opened)

        tabs_count = len(driver.window_handles)
        driver.switch_to.window(external_window)
        if "/safety/go/" in driver.current_url:
            wait_span_click(driver, "Continue", 2, True, False)
        application_link = driver.current_url
        print_lg('Got the external application link "{}"'.format(application_link))
        if close_tabs and driver.current_window_handle != linkedIn_tab: driver.close()
        driver.switch_to.window(linkedIn_tab)
        return False, application_link, tabs_count
    except Exception as e:
        logger.warning("Failed to open external application link: %s: %s", type(e).__name__, e)
        print_lg(
            f"Failed to open external application link: {type(e).__name__}: {e}"
        )
        failed_job(job_id, job_link, resume, date_listed, "Could not click the external Apply link or open its tab.", e, application_link, screenshot_name)
        global failed_count
        failed_count += 1
        return True, application_link, tabs_count



# Easy Apply modal buttons. All of these are `type="button"`, so type is no help, and all of
# them must be searched INSIDE the dialog: document-wide, "Next" also matches the search
# results pagination control (aria-label "View next page").
next_button_xpath = ".//button[.//span[normalize-space(.)='Next']]"
review_button_xpath = './/button[@aria-label="Review your application" or normalize-space(.)="Review"]'
submit_button_xpath = './/button[@aria-label="Submit application" or normalize-space(.)="Submit application"]'

# Easy Apply detection strategies, tried in order, most stable signal first. Current LinkedIn
# renders use a generated class and expose the action through the button's aria-label.
# Whatever matches is clicked and then confirmed by the Easy Apply modal actually opening; a
# new browser tab instead means the job was external.
easy_apply_locators = [
    ("apply button id", ".//button[@id='jobs-apply-button-id']"),
    ("aria-label", ".//button[contains(@aria-label, 'Easy Apply')]"),
    # ponytail: not seen in the captured DOM, kept as a cheap extra shot before the classes.
    ("in-app apply URL flag", ".//a[contains(@href, 'openSDUIApplyFlow=true')]"),
    ("legacy aria-label", ".//button[contains(@class,'jobs-apply-button') and contains(@aria-label, 'Easy Apply')]"),
    ("button label", ".//button[contains(@class,'jobs-apply-button')][.//span[contains(normalize-space(.), 'Easy Apply')]]"),
    ("apply button", apply_button_xpath),
]

continue_applying_xpath = "//button[normalize-space(.)='Continue applying' or @aria-label='Continue applying']"

def visible_easy_apply_modal(current_driver: WebDriver) -> WebElement | None:
    '''Find Easy Apply's current dialog, including renders without LinkedIn's legacy class.'''
    modal_xpaths = (
        "//*[@role='dialog' and @data-test-modal]",
        "//*[contains(concat(' ', normalize-space(@class), ' '), ' jobs-easy-apply-modal ')]",
        "//*[@role='dialog'][.//button[.//span[normalize-space(.)='Next'] "
        "or @aria-label='Review your application' or @aria-label='Submit application']]",
        "//h2[starts-with(normalize-space(.), 'Apply to ')]/ancestor::*["
        ".//button[.//span[normalize-space(.)='Next'] "
        "or @aria-label='Review your application' or @aria-label='Submit application']][1]",
    )
    for xpath in modal_xpaths:
        for modal in current_driver.find_elements(By.XPATH, xpath):
            try:
                if modal.is_displayed():
                    return modal
            except StaleElementReferenceException:
                continue
    return None


def wait_for_easy_apply_modal(timeout: float = 5) -> WebElement:
    '''Wait for either LinkedIn's job-fit prompt or the application dialog itself.'''
    def find_apply_surface(current_driver):
        try:
            for button in current_driver.find_elements(By.XPATH, continue_applying_xpath):
                if button.is_displayed():
                    return "continue", button
        except StaleElementReferenceException:
            pass
        try:
            modal = visible_easy_apply_modal(current_driver)
            if modal:
                return "modal", modal
        except StaleElementReferenceException:
            pass
        return False

    surface_type, surface = WebDriverWait(driver, timeout).until(find_apply_surface)
    if surface_type == "continue":
        surface.click()
        buffer(click_gap)
        print_lg("Continued past LinkedIn's job-fit warning.")
        return WebDriverWait(driver, timeout).until(visible_easy_apply_modal)
    return surface


def click_easy_apply_step(modal: WebElement) -> bool:
    '''Click the visible Next or Review button inside the current application dialog.'''
    try:
        button = wait_for_displayed(modal, review_button_xpath, 1)
    except TimeoutException:
        try:
            button = wait_for_displayed(modal, next_button_xpath, 2)
        except TimeoutException:
            print_lg("Easy Apply step did not advance: no visible Next or Review button was found.")
            return False
    button_label = (button.text or button.get_dom_attribute("aria-label") or "step button").strip()
    scroll_to_view(driver, button)
    button.click()
    buffer(click_gap)
    print_lg(f'Clicked "{button_label}" in the Easy Apply form.')
    return True


def wait_for_manual_easy_apply_answers(
    questions_list: set,
    work_location: str,
    job_description: str,
    step_number: int,
    timeout: int = 300,
) -> WebElement:
    '''Wait for the user to complete unresolved fields, rechecking the live form while they type.'''
    pending = sorted(unanswered_questions)
    print_lg(
        f"Easy Apply step {step_number}: user input is required for: "
        + "; ".join(pending)
        + f". Complete these fields in Chrome; waiting up to {timeout} seconds. "
        "Do not click Next or Review."
    )

    def fields_completed(_driver):
        current_modal = visible_easy_apply_modal(_driver)
        if not current_modal:
            return False
        answer_questions(
            current_modal,
            questions_list,
            work_location,
            job_description=job_description,
            step_number=step_number,
            log_activity=False,
            allow_ai=False,
        )
        return current_modal if not unanswered_questions else False

    try:
        completed_modal = WebDriverWait(driver, timeout, poll_frequency=1).until(fields_completed)
    except TimeoutException as error:
        still_missing = sorted(unanswered_questions) or pending
        raise UnansweredQuestions(
            f"Timed out waiting for manual answers on Easy Apply step {step_number}: "
            + "; ".join(still_missing)
        ) from error
    print_lg(f"Easy Apply step {step_number}: manual answers detected; continuing.")
    return completed_modal


def follow_company(modal: WebDriver = driver) -> None:
    '''Set the final-step follow-company control to the configured value.'''
    try:
        def selected_state(control: WebElement) -> bool | None:
            if read_control_attribute(control, "role") == "checkbox":
                aria_checked = read_control_attribute(control, "aria-checked").lower()
                if aria_checked in ("true", "false"):
                    return aria_checked == "true"
            try:
                return control.is_selected()
            except (AttributeError, WebDriverException):
                aria_checked = read_control_attribute(control, "aria-checked").lower()
                return aria_checked == "true" if aria_checked in ("true", "false") else None

        follow_checkbox = try_xp(
            modal, ".//input[@id='follow-company-checkbox' and @type='checkbox']", False
        )
        click_target = None
        if follow_checkbox:
            click_target = try_xp(modal, ".//label[@for='follow-company-checkbox']", False)
        else:
            follow_checkbox = try_xp(
                modal,
                ".//*[@role='checkbox' and (contains(translate(@aria-label, "
                "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'follow') "
                "or contains(translate(normalize-space(.), "
                "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'follow'))]",
                False,
            )
            click_target = follow_checkbox

        if not follow_checkbox:
            follow_label = try_xp(
                modal,
                ".//label[contains(translate(normalize-space(.), "
                "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'follow')]",
                False,
            )
            if follow_label:
                follow_checkbox = try_xp(follow_label, ".//input[@type='checkbox']", False)
                if not follow_checkbox:
                    follow_checkbox = try_xp(follow_label, ".//*[@role='checkbox']", False)
                if not follow_checkbox:
                    control_id = read_control_attribute(follow_label, "for")
                    if control_id:
                        follow_checkbox = try_xp(
                            modal,
                            f".//input[@id='{control_id}' and @type='checkbox']",
                            False,
                        )
                click_target = follow_label

        if not follow_checkbox:
            logger.warning("Could not locate the follow-company control in the Easy Apply review step.")
            return

        selected = selected_state(follow_checkbox)
        if selected is None:
            logger.warning("Could not determine the follow-company checkbox state; leaving it unchanged.")
            return
        if selected != follow_companies:
            if click_target:
                click_target.click()
            else:
                follow_checkbox.click()
            selected_after_click = selected_state(follow_checkbox)
            if selected_after_click != follow_companies:
                logger.warning("Follow-company control did not reach the configured state.")
    except Exception as e:
        logger.warning("Failed to update follow companies checkbox! %s", e)
    


#< Failed attempts logging
def failed_job(job_id: str, job_link: str, resume: str, date_listed, error: str, exception: Exception, application_link: str, screenshot_name: str) -> None:
    '''
    Function to update failed jobs list in excel
    '''
    try:
        with open(failed_file_name, 'a', newline='', encoding='utf-8') as file:
            fieldnames = ['Job ID', 'Job Link', 'Resume Tried', 'Date listed', 'Date Tried', 'Assumed Reason', 'Stack Trace', 'External Job link', 'Screenshot Name']
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            if file.tell() == 0: writer.writeheader()
            record = {
                'Job ID': job_id, 'Job Link': job_link, 'Resume Tried': resume,
                'Date listed': date_listed, 'Date Tried': datetime.now(),
                'Assumed Reason': error, 'Stack Trace': exception,
                'External Job link': application_link, 'Screenshot Name': screenshot_name,
            }
            writer.writerow({key: truncate_for_csv(value) for key, value in record.items()})
            file.close()
    except Exception as e:
        logger.error("Failed to update failed jobs list!", exc_info=e)
        pyautogui.alert("Failed to update the excel of failed jobs!\nProbably because of 1 of the following reasons:\n1. The file is currently open or in use by another program\n2. Permission denied to write to the file\n3. Failed to find the file", "Failed Logging")


def screenshot(driver: WebDriver, job_id: str, failedAt: str) -> str:
    '''
    Function to to take screenshot for debugging
    - Returns screenshot name as String
    '''
    screenshot_name = "{} - {} - {}.png".format( job_id, failedAt, str(datetime.now()) )
    path = logs_folder_path+"/screenshots/"+screenshot_name.replace(":",".")
    # special_chars = {'*', '"', '\\', '<', '>', ':', '|', '?'}
    # for char in special_chars:  path = path.replace(char, '-')
    driver.save_screenshot(path.replace("//","/"))
    return screenshot_name
#>



def submitted_jobs(job_id: str, title: str, company: str, work_location: str, work_style: str, description: str, experience_required: int | Literal['Unknown', 'Error in extraction'], 
                   skills: list[str] | Literal['In Development'], hr_name: str | Literal['Unknown'], hr_link: str | Literal['Unknown'], resume: str, 
                   reposted: bool, date_listed: datetime | Literal['Unknown'], date_applied:  datetime | Literal['Pending'], job_link: str, application_link: str, 
                   questions_list: set | None, connect_request: Literal['In Development']) -> None:
    '''
    Function to create or update the Applied jobs CSV file, once the application is submitted successfully
    '''
    try:
        with open(file_name, mode='a', newline='', encoding='utf-8') as csv_file:
            fieldnames = ['Job ID', 'Title', 'Company', 'Work Location', 'Work Style', 'About Job', 'Experience required', 'Skills required', 'HR Name', 'HR Link', 'Resume', 'Re-posted', 'Date Posted', 'Date Applied', 'Job Link', 'External Job link', 'Questions Found', 'Connect Request']
            writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
            if csv_file.tell() == 0: writer.writeheader()
            record = {
                'Job ID': job_id, 'Title': title, 'Company': company, 'Work Location': work_location,
                'Work Style': work_style, 'About Job': description, 'Experience required': experience_required,
                'Skills required': skills, 'HR Name': hr_name, 'HR Link': hr_link, 'Resume': resume,
                'Re-posted': reposted, 'Date Posted': date_listed, 'Date Applied': date_applied,
                'Job Link': job_link, 'External Job link': application_link,
                'Questions Found': questions_list, 'Connect Request': connect_request,
            }
            writer.writerow({key: truncate_for_csv(value) for key, value in record.items()})
        csv_file.close()
    except Exception as e:
        logger.error("Failed to update submitted jobs list!", exc_info=e)
        pyautogui.alert("Failed to update the excel of applied jobs!\nProbably because of 1 of the following reasons:\n1. The file is currently open or in use by another program\n2. Permission denied to write to the file\n3. Failed to find the file", "Failed Logging")



# The "Save this application?" confirmation that the modal's Dismiss button raises.
# `data-control-name` is the language-independent anchor; the text is the fallback.
discard_button_xpath = ".//button[@data-control-name='discard_application_confirm_btn' or contains(normalize-space(.), 'Discard')]"

def easy_apply_modal_is_open() -> bool:
    '''True while an Easy Apply modal is still on screen and swallowing every click.'''
    try: return visible_easy_apply_modal(driver) is not None
    except Exception: return False

# Function to discard the job application
def discard_job() -> None:
    '''
    Close the Easy Apply modal and discard the draft.

    ESCAPE alone does not reliably raise the confirmation, and a modal left open makes
    every later click fail with "Other element would receive the click" - one failed
    discard used to kill the whole run. So: click the real Dismiss button, wait out the
    dialog animation (2s was too short), click Discard, and verify the modal is gone.
    ESCAPE stays as the fallback.
    '''
    for dismiss in (lambda: try_xp(driver, ".//button[@data-test-modal-close-btn]"),
                    lambda: actions.send_keys(Keys.ESCAPE).perform()):
        try: dismiss()
        except Exception as e: logger.warning("Couldn't dismiss the application modal. %s", e)
        wait_xp_click(driver, discard_button_xpath, 5)
        if not easy_apply_modal_is_open(): return
    logger.warning("The Easy Apply modal is still open after trying to discard it.")


def questions_are_stalled(previous_blocked: set | None) -> bool:
    '''
    Called after a pass of `answer_questions`: True when that pass answered nothing new and
    required questions are still unanswered, so LinkedIn will never enable Next and the
    loop can only spin until the attempt ceiling. Not guessing is correct, but it needs an
    exit.
    '''
    return bool(unanswered_questions) and unanswered_questions == previous_blocked






# Function to apply to jobs
def apply_to_jobs(search_terms: list[str]) -> None:
    applied_jobs = get_applied_job_ids()
    rejected_jobs = set()
    blacklisted_companies = set()
    global current_city, failed_count, skip_count, easy_applied_count, external_jobs_count, tabs_count, pause_before_submit, pause_at_failed_question, useNewResume
    current_city = current_city.strip()

    if randomize_search_order:  shuffle(search_terms)
    for searchTerm in search_terms:
        driver.get(build_jobs_search_url(searchTerm))
        print_lg("\n________________________________________________________________________________________________________________________\n")
        print_lg(f'\n>>>> Now searching for "{searchTerm}" <<<<\n\n')

        if not apply_filters():
            return

        current_count = 0
        try:
            while current_count < switch_number:
                # Wait until job listings are loaded
                if not wait_for_job_listings(searchTerm):
                    return

                pagination_element, current_page = get_page_info()

                # Find all job listings in current page
                buffer(3)
                job_index = 0
                while True:
                    # LinkedIn virtualises this list: off-screen <li>s aren't in the DOM yet and
                    # rendered ones go stale as we scroll, so a single snapshot only ever gets
                    # one screenful. Re-query each time instead of holding that snapshot.
                    job_listings = driver.find_elements(By.XPATH, JOB_RESULT_CARD_XPATH)
                    if job_index >= len(job_listings): break
                    result_index = job_index
                    job = job_listings[result_index]
                    job_index += 1
                    if keep_screen_awake: pyautogui.press('shiftright')
                    if current_count >= switch_number: break
                    print_lg("\n-@-\n")

                    job_details = get_job_main_details_with_retry(
                        job, result_index, blacklisted_companies, rejected_jobs
                    )
                    if job_details is None:
                        skip_count += 1
                        continue
                    job_id,title,company,work_location,work_style,skip = job_details
                    
                    if skip: continue
                    # Redundant fail safe check for applied jobs!
                    try:
                        if job_id in applied_jobs or find_by_class(driver, "jobs-s-apply__application-link", 2):
                            print_lg(f'Already applied to "{title} | {company}" job. Job ID: {job_id}!')
                            continue
                    except Exception as e:
                        print_lg(f'Trying to Apply to "{title} | {company}" job. Job ID: {job_id}')

                    job_link = "https://www.linkedin.com/jobs/view/"+job_id
                    application_link = "Easy Applied"
                    date_applied = "Pending"
                    hr_link = "Unknown"
                    hr_name = "Unknown"
                    connect_request = "In Development" # Still in development
                    date_listed = "Unknown"
                    skills = "Needs an AI" # Still in development
                    resume = "Pending"
                    reposted = False
                    questions_list = None
                    screenshot_name = "Not Available"

                    try:
                        rejected_jobs, blacklisted_companies, jobs_top_card = check_blacklist(rejected_jobs,job_id,company,blacklisted_companies)
                    except BlacklistedCompanyError as e:
                        print_lg(e, 'Skipping this job!\n')
                        failed_job(job_id, job_link, resume, date_listed, "Found Blacklisted words in About Company", e, "Skipped", screenshot_name)
                        skip_count += 1
                        continue
                    except Exception as e:
                        logger.warning("Failed to scroll to About Company!")
                        # print_lg(e)



                    # Hiring Manager info
                    try:
                        hr_info_card = WebDriverWait(driver,2).until(EC.presence_of_element_located((By.CLASS_NAME, "hirer-card__hirer-information")))
                        hr_link = hr_info_card.find_element(By.TAG_NAME, "a").get_attribute("href")
                        hr_name = hr_info_card.find_element(By.TAG_NAME, "span").text
                        # if connect_hr:
                        #     driver.switch_to.new_window('tab')
                        #     driver.get(hr_link)
                        #     wait_span_click("More")
                        #     wait_span_click("Connect")
                        #     wait_span_click("Add a note")
                        #     message_box = driver.find_element(By.XPATH, "//textarea")
                        #     message_box.send_keys(connect_request_message)
                        #     if close_tabs: driver.close()
                        #     driver.switch_to.window(linkedIn_tab) 
                        # def message_hr(hr_info_card):
                        #     if not hr_info_card: return False
                        #     hr_info_card.find_element(By.XPATH, ".//span[normalize-space()='Message']").click()
                        #     message_box = driver.find_element(By.XPATH, "//div[@aria-label='Write a message…']")
                        #     message_box.send_keys()
                        #     try_xp(driver, "//button[normalize-space()='Send']")        
                    except Exception:
                        logger.debug("No hiring-manager information is available for job %s.", job_id)


                    # Calculation of date posted
                    if jobs_top_card:
                        try:
                            time_posted_text = jobs_top_card.find_element(
                                By.XPATH, './/span[contains(normalize-space(), " ago")]'
                            ).text
                            print("Time Posted: " + time_posted_text)
                            if time_posted_text.__contains__("Reposted"):
                                reposted = True
                                time_posted_text = time_posted_text.replace("Reposted", "")
                            date_listed = calculate_date_posted(time_posted_text.strip())
                        except Exception as e:
                            logger.warning("Failed to calculate the date posted! %s", e)


                    description, experience_required, skip, reason, message = get_job_description()
                    if skip:
                        print_lg(message)
                        failed_job(job_id, job_link, resume, date_listed, reason, message, "Skipped", screenshot_name)
                        rejected_jobs.add(job_id)
                        skip_count += 1
                        continue

                    
                    if use_AI and description != "Unknown":
                        try:
                            skills = extract_skills(aiClient, description)
                            print_lg(f"Extracted skills using {ai_provider} AI")
                        except Exception as e:
                            logger.warning("Failed to extract skills: %s", e)
                            skills = "Error extracting skills"

                    uploaded = False
                    # Is this an Easy Apply job? Try each locator in `easy_apply_locators` in
                    # turn and confirm by the modal opening; a new browser tab means external.
                    is_easy_apply = False
                    easy_apply_click_error = None
                    for how, xpath in easy_apply_locators:
                        apply_button = try_xp(driver, xpath, False)  # detect only, never click
                        if not apply_button: continue
                        clicked_easy_apply = False
                        try:
                            button_label = (
                                apply_button.get_dom_attribute("aria-label") or apply_button.text or ""
                            )
                            tabs_open = len(driver.window_handles)
                            apply_button.click()
                            clicked_easy_apply = "easy apply" in button_label.casefold()
                            buffer(click_gap)
                            if len(driver.window_handles) > tabs_open:
                                # A new tab opened -> external apply. Close it and return to LinkedIn.
                                driver.switch_to.window(driver.window_handles[-1])
                                if close_tabs and driver.current_window_handle != linkedIn_tab:
                                    driver.close()
                                driver.switch_to.window(linkedIn_tab)
                                print_lg(f"A new tab opened ({how}) - external application.")
                                break
                            wait_for_easy_apply_modal(5)
                            is_easy_apply = True
                            print_lg(f"Easy Apply detected ({how}).")
                            break
                        except Exception as e:
                            print_lg(f"Easy Apply check '{how}' didn't pan out.", e)
                            if clicked_easy_apply:
                                easy_apply_click_error = e
                                break
                            # Don't send Escape here: if the form opened but its modal was
                            # slow to register, Escape can close it and raise a save-draft prompt.
                            break
                    if easy_apply_click_error:
                        logger.warning(
                            "The Easy Apply button was clicked, but its dialog was not detected; "
                            "not treating this as an external application.",
                            exc_info=easy_apply_click_error,
                        )
                        failed_job(
                            job_id, job_link, resume, date_listed,
                            "Easy Apply dialog was not detected after clicking Easy Apply.",
                            easy_apply_click_error, application_link, screenshot_name,
                        )
                        failed_count += 1
                        continue
                    if is_easy_apply:
                        try: 
                            # Bound before the try: the finally below scopes its clicks to the
                            # modal, and an unbound name in there would replace the real failure.
                            modal = driver
                            try:
                                errored = ""
                                resume = "Previous resume"
                                next_button = True
                                questions_list = set()
                                next_counter = 0
                                blocked_questions = None
                                while next_button:
                                    next_counter += 1
                                    if next_counter >= 15: 
                                        if pause_at_failed_question:
                                            screenshot(driver, job_id, "Needed manual intervention for failed question")
                                            pyautogui.alert("Couldn't answer one or more questions.\nPlease click \"Continue\" once done.\nDO NOT CLICK Back, Next or Review button in LinkedIn.\n\n\n\n\nYou can turn off \"Pause at failed question\" setting in config.py", "Help Needed", "Continue")
                                            next_counter = 1
                                            continue
                                        if questions_list:
                                            print_lg(
                                                f"Easy Apply is stalled with {len(unanswered_questions)} unanswered field(s); "
                                                "answer values omitted for privacy."
                                            )
                                        screenshot_name = screenshot(driver, job_id, "Failed at questions")
                                        errored = "stuck"
                                        raise Exception("Seems like stuck in a continuous loop of next, probably because of new questions.")
                                    # LinkedIn replaces the dialog contents between steps; don't
                                    # keep using the WebElement from the previous page.
                                    modal = WebDriverWait(driver, 5).until(visible_easy_apply_modal)
                                    print_lg(f"Easy Apply step {next_counter}: checking prefilled answers and form fields.")
                                    questions_list = answer_questions(
                                        modal,
                                        questions_list,
                                        work_location,
                                        job_description=description,
                                        step_number=next_counter,
                                    )
                                    if unanswered_questions:
                                        if run_in_background:
                                            raise UnansweredQuestions(
                                                f"Skipping step {next_counter}; manual answers are required for: "
                                                + "; ".join(sorted(unanswered_questions))
                                            )
                                        modal = wait_for_manual_easy_apply_answers(
                                            questions_list,
                                            work_location,
                                            description,
                                            next_counter,
                                        )
                                    # `pause_at_failed_question` users want the manual prompt the
                                    # counter above gives them, so only bail out when it is off.
                                    if not pause_at_failed_question and questions_are_stalled(blocked_questions):
                                        errored = "stuck"
                                        raise UnansweredQuestions(
                                            'Skipping "{}" - no answer in config/questions.py for:\n  {}'.format(
                                                title, "\n  ".join(sorted(unanswered_questions))))
                                    blocked_questions = set(unanswered_questions)
                                    if useNewResume and not uploaded: uploaded, resume = upload_resume(modal, default_resume_path)
                                    # Scoped to the dialog on purpose: a document-wide search
                                    # for "Next" matches the search results PAGINATION control
                                    # (aria-label "View next page") and paged away mid-application.
                                    try:
                                        if not click_easy_apply_step(modal):
                                            errored = "nose"
                                            break
                                    except ElementClickInterceptedException:
                                        print_lg(
                                            f"Easy Apply step {next_counter}: Next/Review click was intercepted; "
                                            "the step did not advance."
                                        )
                                        break

                            except NoSuchElementException: errored = "nose"
                            finally:
                                # Nothing in here may raise: an exception raised in a finally
                                # REPLACES the pending one, which is why every failure used to be
                                # logged as "Failed to click Submit application" with no cause.
                                # Record the reason and raise it after the try instead.
                                discard_reason = None
                                if questions_list and errored != "stuck": 
                                    print_lg(
                                        f"Easy Apply activity: reviewed {len(questions_list)} field record(s); "
                                        "answer values omitted for privacy."
                                    )
                                wait_xp_click(modal, review_button_xpath, 1, scrollTop=True)
                                cur_pause_before_submit = pause_before_submit
                                if errored == "stuck":
                                    discard_reason = "Required questions left unanswered."
                                elif stop_before_submit:
                                    print_lg('"stop_before_submit" is on: reached the Review step with everything filled in. Discarding this application instead of submitting it.')
                                    raise StoppedBeforeSubmit("Reached Review with everything filled in, then discarded because stop_before_submit is on.")
                                elif errored != "stuck" and cur_pause_before_submit:
                                    decision = pyautogui.confirm('1. Please verify your information.\n2. If you edited something, please return to this final screen.\n3. DO NOT CLICK "Submit Application".\n\n\n\n\nYou can turn off "Pause before submit" setting in config.py\nTo TEMPORARILY disable pausing, click "Disable Pause"', "Confirm your information",["Disable Pause", "Discard Application", "Submit Application"])
                                    if decision == "Discard Application": discard_reason = "Job application discarded by user!"
                                    else: pause_before_submit = False if "Disable Pause" == decision else True
                                    # try_xp(modal, ".//span[normalize-space(.)='Review']")
                                if not discard_reason:
                                    follow_company(modal)
                                    if wait_xp_click(modal, submit_button_xpath, 2, scrollTop=True): 
                                        date_applied = datetime.now()
                                        if not wait_span_click(driver, "Done", 2): actions.send_keys(Keys.ESCAPE).perform()
                                    elif errored != "stuck" and cur_pause_before_submit and "Yes" in pyautogui.confirm("You submitted the application, didn't you 😒?", "Failed to find Submit Application!", ["Yes", "No"]):
                                        date_applied = datetime.now()
                                        wait_span_click(driver, "Done", 2)
                                    else:
                                        logger.warning("Since, Submit Application failed, discarding the job application...")
                                        # if screenshot_name == "Not Available":  screenshot_name = screenshot(driver, job_id, "Failed to click Submit application")
                                        # else:   screenshot_name = [screenshot_name, screenshot(driver, job_id, "Failed to click Submit application")]
                                        if errored == "nose": discard_reason = "Failed to click Submit application 😑"
                            # Outside the finally, so this only runs when no real exception is
                            # already on its way up - it can't destroy the genuine cause any more.
                            if discard_reason: raise Exception(discard_reason)

                        except StoppedBeforeSubmit as e:
                            # Not a failure: the dry run did what it was asked. Counting it as
                            # failed made a perfectly good stop_before_submit run read as 0/0/all-failed.
                            print_lg(str(e))
                            skip_count += 1
                            discard_job()
                            continue

                        except UnansweredQuestions as e:
                            print_lg(str(e))
                            print_lg("Add those answers to config/questions.py and re-run to apply to this job.")
                            skip_count += 1
                            discard_job()
                            continue

                        except Exception as e:
                            logger.warning("Failed to Easy apply!")
                            # print_lg(e)
                            critical_error_log("Somewhere in Easy Apply process",e)
                            failed_job(job_id, job_link, resume, date_listed, "Problem in Easy Applying", e, application_link, screenshot_name)
                            failed_count += 1
                            discard_job()
                            continue
                    else:
                        # Case 2: Apply externally
                        skip, application_link, tabs_count = external_apply(pagination_element, job_id, job_link, resume, date_listed, application_link, screenshot_name)
                        if dailyEasyApplyLimitReached:
                            print_lg("\n###############  Daily application limit for Easy Apply is reached!  ###############\n")
                            return
                        if skip: continue

                    submitted_jobs(job_id, title, company, work_location, work_style, description, experience_required, skills, hr_name, hr_link, resume, reposted, date_listed, date_applied, job_link, application_link, questions_list, connect_request)
                    if uploaded:   useNewResume = False

                    print_lg(f'Successfully saved "{title} | {company}" job. Job ID: {job_id} info')
                    current_count += 1
                    if application_link == "Easy Applied": easy_applied_count += 1
                    else:   external_jobs_count += 1
                    applied_jobs.add(job_id)



                # Switching to next page
                if pagination_element == None:
                    print_lg("Couldn't find pagination element, probably at the end page of results!")
                    break
                if not click_next_results_page(pagination_element, current_page):
                    break

        except (NoSuchWindowException, InvalidSessionIdException) as e:
            logger.error("The browser window was closed or the session became invalid. Stopping.", exc_info=e)
            raise e  # let the outer handler deal with it
        except WebDriverException as e:
            logger.error("A WebDriver error occurred while reading job listings; the browser may still be open.", exc_info=e)
            raise e
        except Exception as e:
            logger.error("Could not read the job listings.")
            critical_error_log("In Applier", e)
            try:
                print_lg(driver.page_source, pretty=True)
            except Exception as dump_error:
                logger.warning("Could not capture the page source; the browser may have crashed. %s", dump_error)

        
def run(total_runs: int) -> int:
    if dailyEasyApplyLimitReached:
        return total_runs
    print_lg("\n########################################################################################################################\n")
    print_lg(f"Date and Time: {datetime.now()}")
    print_lg(f"Cycle number: {total_runs}")
    print_lg(f"Currently looking for jobs posted within '{date_posted}' and sorting them by '{sort_by}'")
    apply_to_jobs(search_terms)
    print_lg("########################################################################################################################\n")
    # Only wait between cycles when there is actually going to be another cycle. This used
    # to run at the end of every single run, which reads as a 10 minute hang.
    if run_non_stop and not dailyEasyApplyLimitReached:
        print_lg("Sleeping for 10 min...")
        sleep(300)
        print_lg("Few more min... Gonna start with in next 5 min...")
        sleep(300)
    buffer(3)
    return total_runs + 1



linkedIn_tab = False

def main() -> None:
    pyautogui.alert("Please consider sponsoring this project at:\n\nhttps://github.com/sponsors/GodsScion\n\n", "Support the project", "Okay")
    total_runs = 1
    try:
        global linkedIn_tab, tabs_count, useNewResume, aiClient
        alert_title = "Error Occurred. Closing Browser!"
        validate_config()
        
        if not os.path.exists(default_resume_path):
            pyautogui.alert(text='Your default resume "{}" is missing! Please update it\'s folder path "default_resume_path" in config.py\n\nOR\n\nAdd a resume with exact name and path (check for spelling mistakes including cases).\n\n\nFor now the bot will continue using your previous upload from LinkedIn!'.format(default_resume_path), title="Missing Resume", button="OK")
            useNewResume = False
        
        # Login to LinkedIn
        tabs_count = len(driver.window_handles)
        driver.get("https://www.linkedin.com/login")
        if not is_logged_in_LN(): login_LN()
        
        linkedIn_tab = driver.current_window_handle

        if use_AI:
            aiClient = create_ai_client()

        # Start applying to jobs
        driver.switch_to.window(linkedIn_tab)
        total_runs = run(total_runs)
        while(run_non_stop):
            if cycle_date_posted:
                date_options = ["Any time", "Past month", "Past week", "Past 24 hours"]
                global date_posted
                date_posted = date_options[date_options.index(date_posted)+1 if date_options.index(date_posted)+1 > len(date_options) else -1] if stop_date_cycle_at_24hr else date_options[0 if date_options.index(date_posted)+1 >= len(date_options) else date_options.index(date_posted)+1]
            if alternate_sortby:
                global sort_by
                sort_by = "Most recent" if sort_by == "Most relevant" else "Most relevant"
                total_runs = run(total_runs)
                sort_by = "Most recent" if sort_by == "Most relevant" else "Most relevant"
            total_runs = run(total_runs)
            if dailyEasyApplyLimitReached:
                break
        

    except (NoSuchWindowException, InvalidSessionIdException) as e:
        logger.error("The browser window was closed or the session became invalid. Exiting.", exc_info=e)
    except WebDriverException as e:
        logger.error("A WebDriver error occurred; this does not necessarily mean Chrome closed. Exiting.", exc_info=e)
    except Exception as e:
        critical_error_log("In Applier Main", e)
        pyautogui.alert(e,alert_title)
    finally:
        summary = "Total runs: {}\nJobs Easy Applied: {}\nExternal job links collected: {}\nTotal applied or collected: {}\nFailed jobs: {}\nIrrelevant jobs skipped: {}\n".format(total_runs,easy_applied_count,external_jobs_count,easy_applied_count + external_jobs_count,failed_count,skip_count)
        print_lg(summary)
        print_lg("\n\nTotal runs:                     {}".format(total_runs))
        print_lg("Jobs Easy Applied:              {}".format(easy_applied_count))
        print_lg("External job links collected:   {}".format(external_jobs_count))
        print_lg("                              ----------")
        print_lg("Total applied or collected:     {}".format(easy_applied_count + external_jobs_count))
        print_lg("\nFailed jobs:                    {}".format(failed_count))
        print_lg("Irrelevant jobs skipped:        {}\n".format(skip_count))
        if randomly_answered_questions: print_lg("\n\nQuestions randomly answered:\n  {}  \n\n".format(";\n".join(str(question) for question in randomly_answered_questions)))
        quotes = choice([
            "Never quit. You're one step closer than before. - Sai Vignesh Golla", 
            "All the best with your future interviews, you've got this. - Sai Vignesh Golla", 
            "Keep up with the progress. You got this. - Sai Vignesh Golla", 
            "If you're tired, learn to take rest but never give up. - Sai Vignesh Golla",
            "Success is not final, failure is not fatal, It is the courage to continue that counts. - Winston Churchill (Not a sponsor)",
            "Believe in yourself and all that you are. Know that there is something inside you that is greater than any obstacle. - Christian D. Larson (Not a sponsor)",
            "Every job is a self-portrait of the person who does it. Autograph your work with excellence. - Jessica Guidobono (Not a sponsor)",
            "The only way to do great work is to love what you do. If you haven't found it yet, keep looking. Don't settle. - Steve Jobs (Not a sponsor)",
            "Opportunities don't happen, you create them. - Chris Grosser (Not a sponsor)",
            "The road to success and the road to failure are almost exactly the same. The difference is perseverance. - Colin R. Davis (Not a sponsor)",
            "Obstacles are those frightful things you see when you take your eyes off your goal. - Henry Ford (Not a sponsor)",
            "The only limit to our realization of tomorrow will be our doubts of today. - Franklin D. Roosevelt (Not a sponsor)",
            ])
        sponsors = "Be the first to have your name here!"
        timeSaved = (easy_applied_count * 80) + (external_jobs_count * 20) + (skip_count * 10)
        timeSavedMsg = ""
        if timeSaved > 0:
            timeSaved += 60
            timeSavedMsg = f"In this run, you saved approx {round(timeSaved/60)} mins ({timeSaved} secs), please consider supporting the project."
        msg = f"{quotes}\n\n\n{timeSavedMsg}\nYou can also get your quote and name shown here, or prioritize your bug reports by supporting the project at:\n\nhttps://github.com/sponsors/GodsScion\n\n\nSummary:\n{summary}\n\n\nBest regards,\nSai Vignesh Golla\nhttps://www.linkedin.com/in/saivigneshgolla/\n\nTop Sponsors:\n{sponsors}"
        pyautogui.alert(msg, "Exiting..")
        print_lg(msg,"Closing the browser...")
        if tabs_count >= 10:
            msg = "NOTE: IF YOU HAVE MORE THAN 10 TABS OPENED, PLEASE CLOSE OR BOOKMARK THEM!\n\nOr it's highly likely that application will just open browser and not do anything next time!" 
            pyautogui.alert(msg,"Info")
            print_lg("\n"+msg)
        if use_AI and aiClient:
            try:
                close_ai_client(aiClient)
                print_lg(f"Closed {ai_provider} AI client.")
            except Exception as e:
                logger.warning("Failed to close AI client: %s", e)
        try:
            if driver:
                driver.quit()
        except WebDriverException as e:
            print_lg("Browser already closed.", e)
        except Exception as e: 
            critical_error_log("When quitting...", e)


if __name__ == "__main__":
    main()

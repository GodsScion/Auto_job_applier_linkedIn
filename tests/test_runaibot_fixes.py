'''
Regression tests for the runAiBot.py fixes. Selenium can't drive a real browser here,
so the browser session is stubbed out at import time and the DOM is faked with small
objects that answer find_element / find_elements.

Each test fails if the specific bug it covers comes back.

License: MIT  (https://opensource.org/license/mit)
'''

import os
import sys
import types
from urllib.parse import parse_qs, urlparse

import pytest
from selenium.common.exceptions import ElementClickInterceptedException, NoSuchElementException, StaleElementReferenceException, TimeoutException


@pytest.fixture(scope="module")
def bot():
    '''Import runAiBot with a stubbed browser session, so importing it never opens Chrome.'''
    fake_chrome = types.ModuleType("modules.open_chrome")
    fake_chrome.options = fake_chrome.driver = fake_chrome.actions = fake_chrome.wait = None
    sys.modules["modules.open_chrome"] = fake_chrome
    import runAiBot
    return runAiBot


class FakeElement:
    '''Stand-in for a WebElement: `children` maps an XPath/class to what it resolves to.'''

    def __init__(self, text="", value="", children=None, attributes=None):
        self.text = text
        self.value = value
        self.children = children or {}
        self.attributes = attributes or {}
        self.cleared = False
        self.clicked = False

    def clear(self):
        self.cleared = True
        self.value = ""

    def send_keys(self, keys):
        self.value += str(keys)

    def get_attribute(self, name):
        return self.value if name == "value" else self.attributes.get(name)

    def get_dom_attribute(self, name):
        return self.attributes.get(name)

    def is_selected(self):
        return False

    def is_displayed(self):
        return True

    def is_enabled(self):
        return True

    def click(self):
        self.clicked = True

    def find_element(self, by, locator):
        if locator in self.children:
            return self.children[locator]
        raise NoSuchElementException(locator)

    def find_elements(self, by, locator):
        found = self.children.get(locator)
        if isinstance(found, list):
            return found
        return [found] if found else []


# --------------------------- A: the do_actions UnboundLocalError -------------------
def test_textarea_question_without_an_earlier_text_input(bot, monkeypatch):
    '''A cover-letter textarea used to read do_actions, which only the text branch set.'''
    typed = []
    monkeypatch.setattr(bot, "human_type", lambda target, text: typed.append((target, text)), raising=False)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    textarea = FakeElement()
    question = FakeElement(children={
        ".//textarea": textarea,
        ".//label[@for]": FakeElement(text="Cover letter"),
    })
    modal = FakeElement(children={".//div[@data-test-form-element]": [question]})

    monkeypatch.setattr(bot, "cover_letter", "")
    monkeypatch.setattr(bot, "use_AI", False)
    answered = bot.answer_questions(modal, set(), "Remote")   # used to raise UnboundLocalError

    assert len(answered) == 1
    assert not textarea.cleared
    assert typed == []                              # No configured answer; leave the empty field untouched.
    assert "Cover letter" in bot.unanswered_questions


def test_text_question_is_typed_through_human_type(bot, monkeypatch):
    typed = []
    monkeypatch.setattr(bot, "human_type", lambda target, text: typed.append((target, text)), raising=False)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    text_input = FakeElement()
    question = FakeElement(children={
        ".//input[@type='text']": text_input,
        ".//label[@for]": FakeElement(text="First name"),
    })
    modal = FakeElement(children={".//div[@data-test-form-element]": [question]})

    bot.answer_questions(modal, set(), "Remote")

    assert typed == [(text_input, bot.first_name)]


def test_prefilled_text_value_is_preserved_and_logged_without_value(bot, monkeypatch):
    private_value = "private.user@example.test"
    text_input = FakeElement(value=private_value)
    question = FakeElement(children={
        ".//input[@type='text']": text_input,
        ".//label[@for]": FakeElement(text="Email address"),
    })
    modal = FakeElement(children={".//div[@data-test-form-element]": [question]})
    log_messages = []
    typed = []
    monkeypatch.setattr(bot, "overwrite_previous_answers", False)
    monkeypatch.setattr(bot, "human_type", lambda target, value: typed.append(value))
    monkeypatch.setattr(bot, "print_lg", lambda *messages, **kwargs: log_messages.extend(messages))

    bot.answer_questions(modal, set(), "Remote", step_number=2)

    assert text_input.value == private_value
    assert not text_input.cleared
    assert typed == []
    assert any("Easy Apply step 2" in message and "prefilled value present and retained" in message for message in log_messages)
    assert private_value not in "\n".join(log_messages)


def test_bot_filled_text_value_is_verified_and_not_logged(bot, monkeypatch):
    private_value = "Private Applicant Name"
    text_input = FakeElement()
    question = FakeElement(children={
        ".//input[@type='text']": text_input,
        ".//label[@for]": FakeElement(text="First name"),
    })
    modal = FakeElement(children={".//div[@data-test-form-element]": [question]})
    log_messages = []
    monkeypatch.setattr(bot, "first_name", private_value)
    monkeypatch.setattr(bot, "overwrite_previous_answers", False)

    def type_answer(target, value):
        target.value = value

    monkeypatch.setattr(bot, "human_type", type_answer)
    monkeypatch.setattr(bot, "print_lg", lambda *messages, **kwargs: log_messages.extend(messages))

    bot.answer_questions(modal, set(), "Remote", step_number=3)

    assert text_input.value == private_value
    assert any("Easy Apply step 3" in message and "bot filled an answer and the field value was verified" in message for message in log_messages)
    assert private_value not in "\n".join(log_messages)


@pytest.mark.parametrize(
    "label, setting, configured_value",
    [
        ("Please enter your current ctc in INR", "current_ctc", "765432"),
        ("Please enter your current annual compensation in INR", "current_ctc", "765432"),
        ("Please enter your expected ctc in INR", "desired_salary", "1234567"),
        ("Please enter your expected annual compensation in INR", "desired_salary", "1234567"),
        ("Please enter your notice period in days", "notice_period", "45"),
    ],
)
def test_aria_label_custom_inputs_use_profile_settings(bot, monkeypatch, label, setting, configured_value):
    field = FakeElement(attributes={"aria-label": label, "type": "text"})
    question_wrapper = FakeElement(children={
        ".//input[@type='text']": field,
        ".//input[@type='text' or @type='number']": field,
    })
    field.children["ancestor::div[1]"] = question_wrapper

    class CustomFormModal(FakeElement):
        def find_elements(self, by, locator):
            if locator == ".//div[@data-test-form-element]":
                return []
            if "input[@aria-label" in locator:
                return [field]
            return []

    log_messages = []
    monkeypatch.setattr(bot, setting, configured_value)
    monkeypatch.setattr(bot, "overwrite_previous_answers", False)
    monkeypatch.setattr(bot, "human_type", lambda target, value: setattr(target, "value", value))
    monkeypatch.setattr(bot, "print_lg", lambda *messages, **kwargs: log_messages.extend(messages))

    bot.answer_questions(CustomFormModal(), set(), "Kochi", step_number=4)

    assert field.value == configured_value
    assert any(label in message and "verified" in message for message in log_messages)
    assert configured_value not in "\n".join(log_messages)


def test_custom_aria_label_fields_are_counted_and_unknown_questions_logged(bot, monkeypatch):
    label = "Please enter your referral source"
    field = FakeElement(attributes={"aria-label": label, "type": "text"})
    wrapper = FakeElement(children={
        ".//input[@type='text']": field,
        ".//input[@type='text' or @type='number']": field,
    })
    field.children["ancestor::div[1]"] = wrapper

    class CustomFormModal(FakeElement):
        def find_elements(self, by, locator):
            if locator == ".//div[@data-test-form-element]":
                return []
            if "input[@aria-label" in locator:
                return [field]
            return []

    log_messages = []
    monkeypatch.setattr(bot, "overwrite_previous_answers", False)
    monkeypatch.setattr(bot, "use_AI", False)
    monkeypatch.setattr(bot, "print_lg", lambda *messages, **kwargs: log_messages.extend(messages))

    bot.answer_questions(CustomFormModal(), set(), "Kochi", step_number=2)

    assert label in bot.unanswered_questions
    assert any(label in message and "no profile/config answer matched" in message for message in log_messages)


def test_manual_answer_wait_resumes_after_user_fills_custom_field(bot, monkeypatch):
    label = "Please enter your referral source"
    field = FakeElement(attributes={"aria-label": label, "type": "text"})
    wrapper = FakeElement(children={
        ".//input[@type='text']": field,
        ".//input[@type='text' or @type='number']": field,
    })
    field.children["ancestor::div[1]"] = wrapper

    class CustomFormModal(FakeElement):
        def find_elements(self, by, locator):
            if locator == ".//div[@data-test-form-element]":
                return []
            if "input[@aria-label" in locator:
                return [field]
            return []

    modal = CustomFormModal()

    class FakeDriver:
        def find_elements(self, by, locator):
            if "Apply to " in locator:
                return [modal]
            return []

    class UserCompletesFieldWait:
        def __init__(self, driver, timeout, poll_frequency=0.5):
            self.driver = driver

        def until(self, condition):
            field.value = "Referral"
            result = condition(self.driver)
            if not result:
                raise TimeoutException("Manual field remained unresolved")
            return result

    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "WebDriverWait", UserCompletesFieldWait)
    monkeypatch.setattr(bot, "use_AI", False)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)
    bot.unanswered_questions.clear()
    bot.unanswered_questions.add(label)

    result = bot.wait_for_manual_easy_apply_answers(set(), "Kochi", "Description", 2)

    assert result is modal
    assert not bot.unanswered_questions
    assert field.value == "Referral"


# ------------------------------ K: whole-word bad words ----------------------------
@pytest.mark.parametrize("text, words, expected", [
    ("Senior JavaScript Engineer", ["java"], None),          # the #95 bug: java != javascript
    ("Strong Java and Spring experience", ["java"], "java"),
    ("Backend role, ASP.NET Core", [".NET"], ".NET"),        # leading dot must still match
    ("We use .NETWORKING gear", [".NET"], None),
    ("No C2C please", ["No C2C"], "No C2C"),                 # multi-word phrases still work
    ("Must be a US Citizen", ["us citizen"], "us citizen"),  # case insensitive
    ("Rubyists welcome", ["Ruby"], None),
])
def test_find_bad_word_matches_whole_words_only(bot, text, words, expected):
    assert bot.find_bad_word(text, words) == expected


def test_a_javascript_job_is_not_skipped_by_the_bad_word_java(bot, monkeypatch):
    monkeypatch.setattr(bot, "bad_words", ["java"])
    monkeypatch.setattr(bot, "security_clearance", True)     # keep the clearance scan out of it
    monkeypatch.setattr(bot, "current_experience", -1)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *a, **k: None)
    monkeypatch.setattr(bot, "find_by_class",
                        lambda *a, **k: FakeElement(text="Senior JavaScript engineer, React and Node."))

    description, experience, skip, reason, message = bot.get_job_description()

    assert skip is False
    assert description.startswith("Senior JavaScript")


# ------------------------- F: recommended_wait was inverted ------------------------
def test_recommended_filter_wait_is_not_inverted(bot):
    assert bot.recommended_filter_wait(1) == 1    # the default click_gap must still pause
    assert bot.recommended_filter_wait(3) == 1
    assert bot.recommended_filter_wait(0) == 0    # only "no click gap" means no pause


def test_job_results_timeout_is_not_reported_as_a_closed_browser(bot, monkeypatch):
    class TimeoutWait:
        def until(self, condition):
            raise TimeoutException("no job cards appeared")

    messages = []
    monkeypatch.setattr(bot, "wait", TimeoutWait())
    monkeypatch.setattr(bot.logger, "error", lambda message, *args, **kwargs: messages.append(message))

    assert bot.wait_for_job_listings("Software Engineer") is False
    assert "Timed out waiting for LinkedIn job results" in messages[0]
    assert "does not mean Chrome closed" in messages[0]


def test_search_location_accepts_accessible_label_or_placeholder(bot, monkeypatch):
    location_input = FakeElement()
    suggestion = FakeElement(text="Bengaluru, Karnataka, India")
    searched = {}
    typed = []

    def find_location(_driver, xpath, timeout):
        if "listbox" in xpath:
            searched["suggestion_xpath"] = xpath
            return suggestion
        searched["input_xpath"] = xpath
        searched["timeout"] = timeout
        return location_input

    monkeypatch.setattr(bot, "search_location", "Bengaluru, Karnataka, India")
    monkeypatch.setattr(bot, "driver", object())
    monkeypatch.setattr(bot, "wait_for_displayed", find_location)
    monkeypatch.setattr(bot, "human_type", lambda element, value: typed.append((element, value)))
    monkeypatch.setattr(bot, "sleep", lambda *args: None)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "buffer", lambda *args: None)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    assert bot.set_search_location() is True

    assert "@aria-label" in searched["input_xpath"]
    assert "@placeholder" in searched["input_xpath"]
    assert "@contenteditable='true'" in searched["input_xpath"]
    assert searched["timeout"] == 5
    assert typed == [(location_input, "Bengaluru, Karnataka, India")]
    assert suggestion.clicked
    assert "@role='option'" in searched["suggestion_xpath"]


def test_search_location_opens_dropdown_for_contenteditable_editor(bot, monkeypatch):
    class SearchDriver:
        current_url = (
            "https://www.linkedin.com/jobs/search/?keywords=Engineer"
            "&distance=24.8548384"
        )

        def get(self, url):
            self.current_url = url

    location_button = FakeElement()
    location_input = FakeElement()
    suggestion = FakeElement(text="Bengaluru, Karnataka, India")
    typed = []
    lookups = []

    def find_location(_driver, xpath, _timeout):
        lookups.append(xpath)
        if len(lookups) == 1:
            raise TimeoutException("location editor is hidden until its dropdown is opened")
        if "@role='button'" in xpath:
            return location_button
        if "@role='option'" in xpath:
            return suggestion
        return location_input

    monkeypatch.setattr(bot, "search_location", "Bengaluru")
    monkeypatch.setattr(bot, "driver", SearchDriver())
    monkeypatch.setattr(bot, "wait_for_displayed", find_location)
    monkeypatch.setattr(bot, "human_type", lambda element, value: typed.append((element, value)))
    monkeypatch.setattr(bot, "sleep", lambda *args: None)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "buffer", lambda *args: None)

    assert bot.set_search_location() is True
    assert location_button.clicked
    assert "@contenteditable='true'" in lookups[0]
    assert "@role='button'" in lookups[1]
    assert typed == [(location_input, "Bengaluru")]
    assert suggestion.clicked


def test_search_location_clicks_first_text_suggestion_when_roles_are_missing(bot, monkeypatch):
    suggestion = FakeElement(text="Bengaluru, Karnataka, India")
    searched = []

    def find_suggestion(_driver, xpath, _timeout):
        searched.append(xpath)
        if len(searched) == 1:
            raise TimeoutException("LinkedIn suggestion has no listbox role")
        return suggestion

    monkeypatch.setattr(bot, "driver", object())
    monkeypatch.setattr(bot, "wait_for_displayed", find_suggestion)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "buffer", lambda *args: None)

    bot.click_first_search_location_suggestion("Bengaluru, Karnataka, India")

    assert "@role='option'" in searched[0]
    assert "bengaluru" in searched[1]
    assert "@contenteditable='true'" in searched[1]
    assert suggestion.clicked


def test_jobs_search_url_encodes_configured_location(bot, monkeypatch):
    monkeypatch.setattr(bot, "search_location", "Kochi, Kerala, India")
    monkeypatch.setattr(bot, "sort_by", "Most recent")
    monkeypatch.setattr(bot, "date_posted", "Past 24 hours")
    monkeypatch.setattr(bot, "easy_apply_only", True)
    monkeypatch.setattr(bot, "search_radius_km", 100)
    monkeypatch.setattr(bot, "experience_level", ["Entry-level", "Manager"])
    monkeypatch.setattr(bot, "job_type", ["Part-time"])
    monkeypatch.setattr(bot, "on_site", ["Remote"])

    url = bot.build_jobs_search_url("Software Engineer")
    params = parse_qs(urlparse(url).query)

    assert params == {
        "keywords": ["Software Engineer"],
        "location": ["Kochi, Kerala, India"],
        "distance": ["62.137096"],
        "sortBy": ["DD"],
        "f_TPR": ["r86400"],
        "f_AL": ["true"],
        "f_SAL": [
            "f_SA_id_227001:276001,278001$"
            "f_SA_id_226001:273001$"
            "f_SA_id_225001:272001"
        ],
    }


def test_jobs_search_url_defaults_to_forty_kilometer_radius(bot, monkeypatch):
    monkeypatch.setattr(bot, "search_location", "Bengaluru")
    monkeypatch.setattr(bot, "search_radius_km", 40)

    params = parse_qs(urlparse(bot.build_jobs_search_url("Software Engineer")).query)

    assert params["distance"] == ["24.8548384"]


def test_jobs_search_url_converts_eighty_kilometers_to_linkedin_miles(bot, monkeypatch):
    monkeypatch.setattr(bot, "search_radius_km", 80)

    params = parse_qs(urlparse(bot.build_jobs_search_url("Software Engineer")).query)

    assert params["distance"] == ["49.7096768"]


def test_search_radius_is_available_in_search_tab():
    import config_schema

    search_fields = next(
        section["fields"] for section in config_schema.SCHEMA
        if section["section"] == "Search"
    )
    radius = next(field for field in search_fields if field["key"] == "search_radius_km")

    assert radius["type"] == "number"
    assert radius["label"] == "Search radius (km)"
    assert not radius.get("advanced", False)


def test_apply_filters_sets_radius_after_submitting_other_filters(bot, monkeypatch):
    class SearchDriver:
        current_url = (
            "https://www.linkedin.com/jobs/search/?keywords=Engineer&geoId=102713980"
            "&distance=24.8548384"
        )

    driver = SearchDriver()
    all_filters_button = FakeElement()

    class ShowResultsButton(FakeElement):
        def click(self):
            super().click()
            driver.current_url = (
                "https://www.linkedin.com/jobs/search/?keywords=Engineer&geoId=102713980"
                "&distance=24.8548384&f_AL=true"
            )

    show_results_button = ShowResultsButton()
    radius_applied_after_filters = []

    def set_radius():
        assert show_results_button.clicked
        radius_applied_after_filters.append(True)
        driver.current_url = (
            "https://www.linkedin.com/jobs/search/?keywords=Engineer&geoId=102713980"
            "&distance=49.70968&f_AL=true"
        )

    monkeypatch.setattr(bot, "driver", driver)
    monkeypatch.setattr(bot, "set_search_location", lambda: True)
    monkeypatch.setattr(bot, "set_search_radius", set_radius)
    monkeypatch.setattr(bot, "companies", ["Acme"])
    monkeypatch.setattr(bot, "location", [])
    monkeypatch.setattr(bot, "industry", [])
    monkeypatch.setattr(bot, "job_function", [])
    monkeypatch.setattr(bot, "job_titles", [])
    monkeypatch.setattr(bot, "benefits", [])
    monkeypatch.setattr(bot, "commitments", [])
    monkeypatch.setattr(bot, "salary", "")
    monkeypatch.setattr(bot, "under_10_applicants", False)
    monkeypatch.setattr(bot, "in_your_network", False)
    monkeypatch.setattr(bot, "fair_chance_employer", False)
    monkeypatch.setattr(bot, "pause_after_filters", False)
    monkeypatch.setattr(bot, "wait", types.SimpleNamespace(until=lambda *_: all_filters_button))
    monkeypatch.setattr(bot, "multi_sel_noWait", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(bot, "wait_for_displayed", lambda *_args, **_kwargs: show_results_button)
    monkeypatch.setattr(bot, "buffer", lambda *_args, **_kwargs: None)

    assert bot.apply_filters() is True
    assert show_results_button.clicked
    assert radius_applied_after_filters == [True]

    params = parse_qs(urlparse(driver.current_url).query)
    assert params["geoId"] == ["102713980"]
    assert params["distance"] == ["49.70968"]
    assert params["f_AL"] == ["true"]


@pytest.mark.parametrize("radius", [-1, 161])
def test_search_radius_validation_rejects_values_outside_linkedin_range(monkeypatch, radius):
    from modules import validator

    monkeypatch.setattr(validator, "search_radius_km", radius)

    with pytest.raises(ValueError):
        validator.validate_search()


def test_search_radius_validation_rejects_unselectable_slider_increment(monkeypatch):
    from modules import validator

    monkeypatch.setattr(validator, "search_radius_km", 82)

    with pytest.raises(ValueError, match="multiple of 5"):
        validator.validate_search()


def test_jobs_search_url_applies_new_experience_and_employment_filters(bot, monkeypatch):
    monkeypatch.setattr(
        bot, "experience_level",
        ["Entry-level", "Senior", "Manager", "Director", "Executive"],
    )
    monkeypatch.setattr(
        bot, "job_type",
        ["Part-time", "Contract", "Internship", "Full-time", "Volunteer"],
    )

    params = parse_qs(urlparse(bot.build_jobs_search_url("Software Engineer")).query)

    assert params["f_SAL"] == [
        "f_SA_id_227001:276001,277001,278001,272003,279001$"
        "f_SA_id_226001:273001,274001,275001,272015,272002"
    ]


def test_url_filters_do_not_require_the_legacy_filter_dialog(bot, monkeypatch):
    for name in (
        "companies", "location", "industry", "job_function", "job_titles",
        "benefits", "commitments",
    ):
        monkeypatch.setattr(bot, name, [])
    monkeypatch.setattr(bot, "salary", "")
    monkeypatch.setattr(bot, "under_10_applicants", False)
    monkeypatch.setattr(bot, "in_your_network", False)
    monkeypatch.setattr(bot, "fair_chance_employer", False)
    monkeypatch.setattr(bot, "pause_after_filters", False)
    monkeypatch.setattr(bot, "set_search_location", lambda: True)
    monkeypatch.setattr(bot, "set_search_radius", lambda: None)
    monkeypatch.setattr(
        bot,
        "wait",
        types.SimpleNamespace(until=lambda *args: pytest.fail("No UI filter dialog should be opened")),
    )

    assert bot.apply_filters() is True


def test_search_location_url_text_does_not_skip_applying_location_filter(bot, monkeypatch):
    class SearchDriver:
        current_url = (
            "https://www.linkedin.com/jobs/search/?keywords=Engineer&location=Kochi"
            "&distance=24.8548384"
        )

        def get(self, url):
            self.current_url = url

    location_input = FakeElement()
    suggestion = FakeElement(text="Kochi, Kerala, India")
    typed = []

    def find_location(_driver, xpath, _timeout):
        if "listbox" in xpath:
            return suggestion
        return location_input

    monkeypatch.setattr(bot, "search_location", "Kochi")
    monkeypatch.setattr(bot, "driver", SearchDriver())
    monkeypatch.setattr(bot, "wait_for_displayed", find_location)
    monkeypatch.setattr(bot, "human_type", lambda element, value: typed.append((element, value)))
    monkeypatch.setattr(bot, "sleep", lambda *args: None)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "buffer", lambda *args: None)

    assert bot.set_search_location() is True
    assert typed == [(location_input, "Kochi")]
    assert suggestion.clicked


def test_search_radius_sets_linkedin_slider_and_submits_results(bot, monkeypatch):
    from selenium.webdriver.common.keys import Keys

    class SearchDriver:
        def __init__(self):
            self.current_url = (
                "https://www.linkedin.com/jobs/search/?keywords=Engineer&geoId=105556991"
                "&distance=24.8548384"
            )

    class RangeSlider(FakeElement):
        def __init__(self):
            super().__init__(value="40", attributes={"min": "0", "max": "160", "step": "5"})

        def send_keys(self, *values):
            for value in values:
                if value == Keys.HOME:
                    self.value = "0"
                else:
                    self.value = str(int(self.value) + value.count(Keys.ARROW_RIGHT) * 5)

    driver = SearchDriver()
    location_button = FakeElement()
    within_button = FakeElement()
    slider = RangeSlider()
    show_results_button = FakeElement()
    within_lookups = []

    def click_show_results():
        show_results_button.clicked = True
        driver.current_url = (
            "https://www.linkedin.com/jobs/search/?keywords=Engineer&geoId=105556991"
            "&distance=49.70968"
        )

    show_results_button.click = click_show_results
    monkeypatch.setattr(bot, "search_radius_km", 80)
    monkeypatch.setattr(bot, "driver", driver)

    def find_radius_control(_driver, xpath, _timeout):
        if "Within " in xpath:
            within_lookups.append(xpath)
            if len(within_lookups) == 1:
                raise TimeoutException("Radius control is inside the Location menu")
            return within_button
        if "Location " in xpath:
            return location_button
        if "input[@type='range']" in xpath:
            return slider
        return show_results_button

    monkeypatch.setattr(bot, "wait_for_displayed", find_radius_control)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *_args, **_kwargs: None)

    bot.set_search_radius()

    assert location_button.clicked
    assert within_button.clicked
    assert slider.value == "80"
    assert show_results_button.clicked
    params = parse_qs(urlparse(driver.current_url).query)
    assert params["geoId"] == ["105556991"]
    assert params["distance"] == ["49.70968"]


def test_default_forty_kilometer_radius_skips_linkedin_slider(bot, monkeypatch):
    monkeypatch.setattr(bot, "search_radius_km", 40)
    monkeypatch.setattr(bot, "driver", object())
    monkeypatch.setattr(
        bot,
        "wait_for_displayed",
        lambda *_args, **_kwargs: pytest.fail("The unchanged default slider should not be opened"),
    )

    bot.set_search_radius()


def test_missing_search_location_does_not_fall_back_to_default(bot, monkeypatch):
    monkeypatch.setattr(bot, "search_location", "Kochi")
    monkeypatch.setattr(bot, "driver", object())
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        bot,
        "wait_for_displayed",
        lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutException("location control missing")),
    )

    assert bot.set_search_location() is False


def test_get_page_info_reads_linkedins_testid_pagination(bot, monkeypatch):
    current_page = FakeElement(text="1", attributes={
        "aria-label": "Page 1",
        "aria-current": "true",
    })
    pagination = FakeElement(children={
        ".//button[@aria-current='true' and starts-with(@aria-label, 'Page ')]": current_page,
    })

    class PaginationDriver:
        def find_element(self, by, locator):
            assert locator == "//ul[@data-testid='pagination-controls-list']/parent::div"
            return pagination

    monkeypatch.setattr(bot, "driver", PaginationDriver())
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)

    assert bot.get_page_info() == (pagination, 1)


def test_click_next_results_page_uses_linkedins_visible_next_button(bot, monkeypatch):
    next_button = FakeElement(text="Next", attributes={
        "data-testid": "pagination-controls-next-button-visible",
    })
    class PaginationDriver:
        def find_elements(self, by, locator):
            if locator == "//button[@data-testid='pagination-controls-next-button-visible']":
                return [next_button]
            return []

    monkeypatch.setattr(bot, "driver", PaginationDriver())
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    assert bot.click_next_results_page(FakeElement(), 1) is True
    assert next_button.clicked


def test_click_next_results_page_reacquires_stale_button(bot, monkeypatch):
    class StaleButton(FakeElement):
        def click(self):
            raise StaleElementReferenceException("pagination rerendered")

    fresh_button = FakeElement(text="Next")

    class PaginationDriver:
        def __init__(self):
            self.lookups = 0

        def find_elements(self, by, locator):
            if locator == "//button[@data-testid='pagination-controls-next-button-visible']":
                self.lookups += 1
                return [StaleButton()] if self.lookups == 1 else [fresh_button]
            return []

    fake_driver = PaginationDriver()
    monkeypatch.setattr(bot, "driver", fake_driver)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    assert bot.click_next_results_page(FakeElement(), 1) is True
    assert fake_driver.lookups == 2
    assert fresh_button.clicked


def test_search_results_layout_reads_card_details(bot, monkeypatch):
    job = FakeElement(text="Python Developer\nADA\nBengaluru (On-site)\nViewed")
    details_link = FakeElement(
        text="Python Developer",
        attributes={"href": "https://www.linkedin.com/jobs/view/123456789/"},
    )
    company_link = FakeElement(
        text="ADA",
        attributes={"href": "https://www.linkedin.com/company/ada/"},
    )

    class DetailsDriver:
        def find_elements(self, by, locator):
            return [company_link] if "/company/" in locator else []

    monkeypatch.setattr(bot, "driver", DetailsDriver())
    monkeypatch.setattr(bot, "easy_apply_only", False)
    monkeypatch.setattr(bot, "wait_for_displayed", lambda *args, **kwargs: details_link)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "buffer", lambda *args, **kwargs: None)

    result = bot.get_search_results_job_details(job, set(), set())

    assert job.clicked
    assert result == ("123456789", "Python Developer", "ADA", "Bengaluru", "On-site", False)


def test_easy_apply_only_skips_unbadged_result_without_opening_it(bot, monkeypatch):
    job = FakeElement(text="Junior Engineer\nNutrola\nRemote\nPosted today")
    monkeypatch.setattr(bot, "easy_apply_only", True)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    result = bot.get_search_results_job_details(job, set(), set())

    assert not job.clicked
    assert result[5] is True


def test_search_results_layout_reacquires_card_after_stale_click(bot, monkeypatch):
    class StaleOnFirstClick(FakeElement):
        def __init__(self, text):
            super().__init__(text=text)
            self.click_count = 0

        def click(self):
            self.click_count += 1
            if self.click_count == 1:
                raise StaleElementReferenceException("card refreshed before click")
            super().click()

    card_text = "Python Developer\nADA\nBengaluru (On-site)\nEasy Apply\nViewed"
    stale_job = StaleOnFirstClick(card_text)
    refreshed_job = FakeElement(text=card_text)
    details_link = FakeElement(
        text="Python Developer",
        attributes={"href": "https://www.linkedin.com/jobs/view/123456789/"},
    )
    company_link = FakeElement(
        text="ADA",
        attributes={"href": "https://www.linkedin.com/company/ada/"},
    )

    class DetailsDriver:
        def find_elements(self, by, locator):
            if locator == bot.JOB_RESULT_CARD_XPATH:
                return [refreshed_job]
            return [company_link] if "/company/" in locator else []

    monkeypatch.setattr(bot, "driver", DetailsDriver())
    monkeypatch.setattr(bot, "easy_apply_only", False)
    monkeypatch.setattr(bot, "wait_for_displayed", lambda *args, **kwargs: details_link)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "buffer", lambda *args, **kwargs: None)

    result = bot.get_search_results_job_details(stale_job, set(), set())

    assert stale_job.click_count == 1
    assert refreshed_job.clicked
    assert result == ("123456789", "Python Developer", "ADA", "Bengaluru", "On-site", False)


def test_search_results_layout_retries_stale_company_links(bot, monkeypatch):
    job = FakeElement(text="Python Developer\nADA\nBengaluru (On-site)\nEasy Apply\nViewed")
    details_link = FakeElement(
        text="Python Developer",
        attributes={"href": "https://www.linkedin.com/jobs/view/123456789/"},
    )
    company_link = FakeElement(
        text="ADA",
        attributes={"href": "https://www.linkedin.com/company/ada/"},
    )

    class StaleCompanyLink:
        @property
        def text(self):
            raise StaleElementReferenceException("stale company anchor")

    class DetailsDriver:
        def __init__(self):
            self.company_reads = 0

        def find_elements(self, by, locator):
            if "/company/" not in locator:
                return []
            self.company_reads += 1
            return [StaleCompanyLink()] if self.company_reads == 1 else [company_link]

    fake_driver = DetailsDriver()
    monkeypatch.setattr(bot, "driver", fake_driver)
    monkeypatch.setattr(bot, "easy_apply_only", False)
    monkeypatch.setattr(bot, "wait_for_displayed", lambda *args, **kwargs: details_link)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "buffer", lambda *args, **kwargs: None)

    result = bot.get_search_results_job_details(job, set(), set())

    assert result[2] == "ADA"
    assert fake_driver.company_reads == 2


def test_job_details_retry_reacquires_card_by_result_position(bot, monkeypatch):
    original_job = FakeElement()
    refreshed_job = FakeElement()
    calls = []

    class FakeDriver:
        def find_elements(self, by, locator):
            assert locator == bot.JOB_RESULT_CARD_XPATH
            return [refreshed_job]

    def read_details(job, blacklisted_companies, rejected_jobs):
        calls.append(job)
        if job is original_job:
            raise StaleElementReferenceException("original card was replaced")
        return ("123", "Developer", "Example", "Kochi", "Remote", False)

    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "get_job_main_details", read_details)

    result = bot.get_job_main_details_with_retry(original_job, 0, set(), set())

    assert calls == [original_job, refreshed_job]
    assert result == ("123", "Developer", "Example", "Kochi", "Remote", False)


def test_job_details_retry_prefers_stable_component_key(bot, monkeypatch):
    component_key = "job-card-component-ref-123"
    original_job = FakeElement(attributes={"componentkey": component_key})
    refreshed_job = FakeElement(attributes={"componentkey": component_key})
    calls = []

    class FakeDriver:
        def find_elements(self, by, locator):
            assert locator == f"//*[@componentkey='{component_key}']"
            return [refreshed_job]

    def read_details(job, blacklisted_companies, rejected_jobs):
        calls.append(job)
        if job is original_job:
            raise StaleElementReferenceException("original card was replaced")
        return ("123", "Developer", "Example", "Kochi", "Remote", False)

    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "get_job_main_details", read_details)

    result = bot.get_job_main_details_with_retry(original_job, 9, set(), set())

    assert calls == [original_job, refreshed_job]
    assert result == ("123", "Developer", "Example", "Kochi", "Remote", False)


def test_job_details_retry_skips_card_after_repeated_stale_references(bot, monkeypatch):
    original_job = FakeElement()

    calls = []

    class FakeDriver:
        def find_elements(self, by, locator):
            return [object()]

    def read_details(job, blacklisted_companies, rejected_jobs):
        calls.append(job)
        raise StaleElementReferenceException("result is still being replaced")

    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "get_job_main_details", read_details)
    monkeypatch.setattr(bot.logger, "warning", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot.logger, "info", lambda *args, **kwargs: None)

    result = bot.get_job_main_details_with_retry(original_job, 0, set(), set())

    assert result is None
    assert len(calls) == 3


def test_job_details_retry_skips_card_after_repeated_click_interceptions(bot, monkeypatch):
    original_job = FakeElement()

    class FakeDriver:
        def find_elements(self, by, locator):
            return [object()]

    def blocked_click(*args, **kwargs):
        raise ElementClickInterceptedException("another LinkedIn layer covers the card")

    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "get_job_main_details", blocked_click)
    monkeypatch.setattr(bot.logger, "warning", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot.logger, "info", lambda *args, **kwargs: None)

    assert bot.get_job_main_details_with_retry(original_job, 0, set(), set()) is None


def test_apply_to_jobs_stops_after_filter_setup_failure(bot, monkeypatch):
    class SearchDriver:
        def __init__(self):
            self.urls = []

        def get(self, url):
            self.urls.append(url)

    fake_driver = SearchDriver()
    monkeypatch.setattr(bot, "driver", fake_driver)
    monkeypatch.setattr(bot, "get_applied_job_ids", lambda: set())
    monkeypatch.setattr(bot, "randomize_search_order", False)
    monkeypatch.setattr(bot, "current_city", "")
    monkeypatch.setattr(bot, "search_location", "")
    monkeypatch.setattr(bot, "apply_filters", lambda: False)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)
    expected_url = bot.build_jobs_search_url("Python Developer")

    bot.apply_to_jobs(["Python Developer", "Front End Developer"])

    assert fake_driver.urls == [expected_url]


@pytest.mark.parametrize("username,password", [
    ("", ""),
    ("sance@example.com", ""),
    ("", "valid_password"),
])
def test_login_with_missing_credentials_uses_manual_login(bot, monkeypatch, username, password):
    manual_login_calls = []
    monkeypatch.setattr(bot, "username", username)
    monkeypatch.setattr(bot, "password", password)
    monkeypatch.setattr(bot, "driver", FakeElement())
    monkeypatch.setattr(bot.driver, "get", lambda url: None, raising=False)
    monkeypatch.setattr(bot, "pyautogui", type("Alerts", (), {"alert": lambda *args: None})())
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        bot,
        "manual_login_retry",
        lambda check_login, limit: manual_login_calls.append((check_login, limit)),
    )
    monkeypatch.setattr(
        bot,
        "fill_visible_input",
        lambda *args, **kwargs: pytest.fail("Should not submit incomplete credentials"),
    )

    bot.login_LN()

    assert manual_login_calls == [(bot.is_logged_in_LN, 2)]


# -------------------- B: an unreadable job description must skip -------------------
def test_unreadable_job_description_skips_the_job(bot, monkeypatch):
    def boom(*args, **kwargs):
        raise NoSuchElementException("jobs-box__html-content")

    def missing_heading(*args, **kwargs):
        raise NoSuchElementException("About the job heading")

    monkeypatch.setattr(bot, "find_by_class", boom)
    monkeypatch.setattr(bot, "wait_for_displayed", missing_heading)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)

    description, experience, skip, reason, message = bot.get_job_description()

    assert description == "Unknown"
    assert skip is True          # never apply to a job whose description we never read
    assert reason and message


def test_reads_job_description_from_modern_linkedin_selector(bot, monkeypatch):
    description = FakeElement(text="Python Developer role. 3+ years of experience.")
    searched = []
    scrolled = []

    def find_description(_driver, class_name, _timeout):
        searched.append(class_name)
        if class_name == "jobs-description-content__text":
            return description
        raise NoSuchElementException(class_name)

    monkeypatch.setattr(
        bot,
        "driver",
        types.SimpleNamespace(
            execute_script=lambda *_: None,
            find_elements=lambda *_: [],
        ),
    )
    monkeypatch.setattr(bot, "find_by_class", find_description)
    monkeypatch.setattr(bot, "scroll_to_view", lambda _driver, element, **kwargs: scrolled.append(element))

    assert bot.read_job_description_text() == description.text
    assert searched == ["jobs-description-content__text"]
    assert scrolled == [description]


def test_expands_job_description_before_reading_text(bot, monkeypatch):
    more_xpath = "//*[contains(@class,'jobs-description')]//span[normalize-space(.)='more']"
    more = FakeElement(text=" more")
    driver = FakeElement(children={more_xpath: [more]})
    driver.execute_script = lambda *_: None
    description = FakeElement(text="HR Operations Manager. 5 years of experience.")
    scrolled = []

    monkeypatch.setattr(bot, "driver", driver)
    monkeypatch.setattr(bot, "buffer", lambda *args: None)
    monkeypatch.setattr(bot, "scroll_to_view", lambda _driver, element, **kwargs: scrolled.append(element))
    monkeypatch.setattr(bot, "find_by_class", lambda *args: description)

    assert bot.read_job_description_text() == description.text
    assert more.clicked
    assert scrolled == [more, description]


def test_reads_job_description_from_about_the_job_section(bot, monkeypatch):
    description = FakeElement(text="Responsibilities include developing and testing software.")

    def missing_class(*args, **kwargs):
        raise NoSuchElementException("description class not found")

    def about_the_job_sibling(_driver, xpath, _timeout):
        assert "normalize-space(.)='About the job'" in xpath
        return description

    monkeypatch.setattr(bot, "find_by_class", missing_class)
    monkeypatch.setattr(bot, "wait_for_displayed", about_the_job_sibling)

    assert bot.read_job_description_text() == description.text


# ------------------ N: missing legacy company markup must not skip jobs -------------
def test_missing_company_markup_is_not_treated_as_a_blacklist_match(bot, monkeypatch):
    class FakeDriver:
        def find_elements(self, by, locator):
            return []

    def missing_top_card(*args):
        raise ValueError("No matching legacy top-card element")

    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "try_find_by_classes", missing_top_card)
    monkeypatch.setattr(bot, "about_company_bad_words", ["Crossover"])
    monkeypatch.setattr(bot, "about_company_good_words", [])
    monkeypatch.setattr(bot, "buffer", lambda *args: None)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    result = bot.check_blacklist(set(), "123", "Example Corp", set())

    assert result == (set(), set(), None)


def test_company_name_blacklist_still_skips_when_company_panel_is_missing(bot, monkeypatch):
    class FakeDriver:
        def find_elements(self, by, locator):
            return []

    def missing_top_card(*args):
        raise ValueError("No matching legacy top-card element")

    rejected_jobs = set()
    blacklisted_companies = set()
    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "try_find_by_classes", missing_top_card)
    monkeypatch.setattr(bot, "about_company_bad_words", ["Crossover"])
    monkeypatch.setattr(bot, "about_company_good_words", [])

    with pytest.raises(bot.BlacklistedCompanyError):
        bot.check_blacklist(rejected_jobs, "123", "Crossover", blacklisted_companies)

    assert rejected_jobs == {"123"}
    assert blacklisted_companies == {"Crossover"}


def test_company_description_blacklist_still_skips(bot, monkeypatch):
    company_panel = FakeElement(text="Crossover builds software.")

    class FakeDriver:
        def find_elements(self, by, locator):
            return [company_panel] if locator == "jobs-company__box" else []

    def missing_top_card(*args):
        raise ValueError("No matching legacy top-card element")

    rejected_jobs = set()
    blacklisted_companies = set()
    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "try_find_by_classes", missing_top_card)
    monkeypatch.setattr(bot, "about_company_bad_words", ["Crossover"])
    monkeypatch.setattr(bot, "about_company_good_words", [])
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args: None)

    with pytest.raises(bot.BlacklistedCompanyError):
        bot.check_blacklist(rejected_jobs, "123", "Example Corp", blacklisted_companies)

    assert rejected_jobs == {"123"}
    assert blacklisted_companies == {"Example Corp"}


# ------------------ H: a run where nothing applied must not report zeros -----------
def test_non_easy_apply_job_is_counted_as_skipped(bot, monkeypatch):
    monkeypatch.setattr(bot, "easy_apply_only", True)
    monkeypatch.setattr(bot, "print_lg", lambda *a, **k: None)
    monkeypatch.setattr(bot, "skip_count", 0)

    skip, link, tabs = bot.external_apply(object(), "1", "link", "resume", None, "Easy Applied", "shot")

    assert skip is True
    assert bot.skip_count == 1


def test_share_profile_preference_is_exposed_in_run_settings():
    import config_schema

    fields = next(
        section["fields"] for section in config_schema.SCHEMA
        if section["section"] == "Run settings"
    )
    preference = next(
        field for field in fields
        if field["key"] == "share_profile_on_external_apply"
    )

    assert preference["config_module"] == "settings"
    assert preference["type"] == "bool"
    assert preference["label"] == "Share profile on external applications"


@pytest.mark.parametrize("tag_name", ["a", "button"])
def test_external_apply_clicks_linkedin_company_website_control(bot, monkeypatch, tag_name):
    class FakeDriver:
        def __init__(self):
            self.window_handles = ["linkedin"]
            self.current_window_handle = "linkedin"
            self.urls = {
                "linkedin": "https://www.linkedin.com/jobs/view/123",
                "external": "https://www.linkedin.com/safety/go/?url=company",
            }
            self.switch_to = types.SimpleNamespace(window=self.switch_window)

        @property
        def current_url(self):
            return self.urls[self.current_window_handle]

        def switch_window(self, handle):
            self.current_window_handle = handle

        def find_element(self, by, locator):
            if locator == bot.external_apply_xpath:
                return external_link
            raise NoSuchElementException(locator)

        def find_elements(self, by, locator):
            return []

    driver = FakeDriver()
    external_attributes = {"aria-label": "Apply on company website"}
    if tag_name == "a":
        external_attributes.update({
            "href": "https://www.linkedin.com/safety/go/?url=company",
            "target": "_blank",
        })
    external_link = FakeElement(attributes=external_attributes)
    external_link.tag_name = tag_name

    def open_external_tab():
        external_link.clicked = True
        driver.window_handles.append("external")

    external_link.click = open_external_tab
    click_order = []

    def scroll_to_external(_driver, element, *_args, **_kwargs):
        assert element is external_link
        click_order.append("scroll")

    original_click = external_link.click

    def click_after_scroll():
        assert click_order == ["scroll"]
        click_order.append("click")
        original_click()

    external_link.click = click_after_scroll
    monkeypatch.setattr(bot, "driver", driver)
    monkeypatch.setattr(bot, "easy_apply_only", False)
    monkeypatch.setattr(bot, "close_tabs", False)
    monkeypatch.setattr(bot, "linkedIn_tab", "linkedin")
    def find_external_control(_driver, xpath, _timeout):
        if xpath == bot.share_profile_continue_xpath:
            raise TimeoutException("No profile-sharing prompt")
        return external_link

    monkeypatch.setattr(bot, "wait_for_displayed", find_external_control)
    monkeypatch.setattr(bot, "scroll_to_view", scroll_to_external)

    class ImmediateWait:
        def __init__(self, current_driver, timeout):
            self.driver = current_driver

        def until(self, condition):
            result = condition(self.driver)
            if not result:
                raise TimeoutException("condition not met")
            return result

    monkeypatch.setattr(bot, "WebDriverWait", ImmediateWait)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)
    continue_clicks = []

    def continue_external(current_driver, *args, **kwargs):
        continue_clicks.append(current_driver.current_window_handle)
        current_driver.urls["external"] = "https://www.capgemini.com/jobs/576461"
        return True

    monkeypatch.setattr(bot, "wait_span_click", continue_external)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "failed_job", lambda *args, **kwargs: pytest.fail("External apply failed"))

    skip, application_link, tabs = bot.external_apply(
        object(), "123", "linkedin-job", "resume", None, "Easy Applied", "shot"
    )

    assert external_link.clicked
    assert "self::button" in bot.external_apply_control_xpath
    assert click_order == ["scroll", "click"]
    assert continue_clicks == ["external"]
    assert skip is False
    assert application_link == "https://www.capgemini.com/jobs/576461"
    assert tabs == 2
    assert driver.current_window_handle == "linkedin"


@pytest.mark.parametrize(
    ("desired_state", "initial_state", "expected_toggle_clicks"),
    [(True, True, 0), (True, False, 1), (False, True, 1)],
)
def test_share_profile_prompt_sets_toggle_and_clicks_continue(
    bot, monkeypatch, desired_state, initial_state, expected_toggle_clicks
):
    class ProfileSwitch(FakeElement):
        def __init__(self, checked):
            super().__init__()
            self.checked = checked

        def is_selected(self):
            return self.checked

    class FakeDriver:
        def __init__(self):
            self.window_handles = ["linkedin"]
            self.current_window_handle = "linkedin"
            self.urls = {
                "linkedin": "https://www.linkedin.com/jobs/view/123",
                "external": "https://www.linkedin.com/safety/go/?url=employer",
            }
            self.switch_to = types.SimpleNamespace(window=self.switch_window)
            self.prompt_visible = False

        @property
        def current_url(self):
            return self.urls[self.current_window_handle]

        def switch_window(self, handle):
            self.current_window_handle = handle

        def find_elements(self, by, locator):
            return []

    driver = FakeDriver()
    toggle_clicks = []
    profile_switch = ProfileSwitch(initial_state)
    switch_track = FakeElement()

    def click_switch_track():
        toggle_clicks.append(True)
        profile_switch.checked = not profile_switch.checked

    switch_track.click = click_switch_track
    prompt_container = FakeElement(children={
        ".//input[@role='switch' and @aria-label='Tap to toggle setting']": [profile_switch],
    })
    profile_switch.children["following-sibling::span[1]"] = switch_track
    apply_control = FakeElement()
    continue_link = FakeElement()
    continue_link.children["./ancestor::*[.//input[@role='switch']][1]"] = prompt_container

    def click_apply_control():
        apply_control.clicked = True
        driver.prompt_visible = True

    apply_control.click = click_apply_control

    def click_continue():
        continue_link.clicked = True
        driver.window_handles.append("external")

    continue_link.click = click_continue

    monkeypatch.setattr(bot, "driver", driver)
    monkeypatch.setattr(bot, "easy_apply_only", False)
    monkeypatch.setattr(bot, "close_tabs", False)
    monkeypatch.setattr(bot, "linkedIn_tab", "linkedin")
    monkeypatch.setattr(bot, "share_profile_on_external_apply", desired_state)
    monkeypatch.setattr(
        bot,
        "wait_for_displayed",
        lambda _driver, xpath, _timeout: (
            continue_link if xpath == bot.share_profile_continue_xpath else apply_control
        ),
    )
    monkeypatch.setattr(bot, "scroll_to_view", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot, "wait_span_click", lambda current_driver, *_args, **_kwargs: (
        current_driver.urls.__setitem__(
            "external", "https://employer.example/jobs/123"
        ) or True
    ))
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "failed_job", lambda *args, **kwargs: pytest.fail("External apply failed"))

    skip, application_link, _tabs = bot.external_apply(
        object(), "123", "linkedin-job", "resume", None, "Easy Applied", "shot"
    )

    assert apply_control.clicked
    assert len(toggle_clicks) == expected_toggle_clicks
    assert profile_switch.is_selected() is desired_state
    assert continue_link.clicked
    assert skip is False
    assert application_link == "https://employer.example/jobs/123"


# --------------------------- C: resilient Easy Apply detection ---------------------
def test_easy_apply_detection_is_an_ordered_fallback_list(bot):
    xpaths = [xpath for _, xpath in bot.easy_apply_locators]
    assert len(xpaths) > 1                                   # fallbacks, not one brittle locator
    # Measured 2026-09-09: `id="jobs-apply-button-id"` is on the real button and is the most
    # stable anchor there is, so it leads. The openSDUIApplyFlow flag was NOT in the captured
    # DOM, so it is kept only as one of the fallbacks.
    assert "jobs-apply-button-id" in xpaths[0]
    assert xpaths[1] == ".//button[contains(@aria-label, 'Easy Apply')]"
    assert any("openSDUIApplyFlow=true" in xpath for xpath in xpaths)
    assert not any("artdeco-button--3" in xpath for xpath in xpaths)

    source = open(os.path.join(os.path.dirname(__file__), os.pardir, "runAiBot.py"), encoding="utf-8").read()
    assert "artdeco-button--3" not in source                 # the size token is gone everywhere


def test_wait_for_easy_apply_modal_handles_delayed_fit_prompt(bot, monkeypatch):
    modal = FakeElement()

    class FakeDriver:
        def __init__(self):
            self.modal = None

        def find_elements(self, by, locator):
            if by == bot.By.XPATH and locator == bot.continue_applying_xpath:
                return [warning_button]
            if by == bot.By.XPATH and locator == "//*[@role='dialog' and @data-test-modal]":
                return [self.modal] if self.modal else []
            return []

    fake_driver = FakeDriver()

    class ContinueButton(FakeElement):
        def click(self):
            super().click()
            fake_driver.modal = modal

    warning_button = ContinueButton(text="Continue applying")

    class ImmediateWait:
        def __init__(self, driver, timeout):
            self.driver = driver

        def until(self, condition):
            result = condition(self.driver)
            if result:
                return result
            raise TimeoutException("No Easy Apply surface appeared")

    monkeypatch.setattr(bot, "driver", fake_driver)
    monkeypatch.setattr(bot, "WebDriverWait", ImmediateWait)
    monkeypatch.setattr(bot, "find_by_class", lambda *args, **kwargs: modal)
    monkeypatch.setattr(bot, "buffer", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    assert bot.wait_for_easy_apply_modal() is modal
    assert warning_button.clicked


def test_wait_for_easy_apply_modal_returns_direct_modal(bot, monkeypatch):
    modal = FakeElement()

    class FakeDriver:
        def find_elements(self, by, locator):
            if by == bot.By.XPATH and locator == bot.continue_applying_xpath:
                return []
            if by == bot.By.XPATH and locator == "//*[@role='dialog' and @data-test-modal]":
                return [modal]
            return []

    class ImmediateWait:
        def __init__(self, driver, timeout):
            self.driver = driver

        def until(self, condition):
            return condition(self.driver)

    monkeypatch.setattr(bot, "driver", FakeDriver())
    monkeypatch.setattr(bot, "WebDriverWait", ImmediateWait)

    assert bot.wait_for_easy_apply_modal() is modal


def test_visible_easy_apply_modal_detects_dialog_with_step_button(bot):
    modal = FakeElement()
    step_dialog_xpath = (
        "//*[@role='dialog'][.//button[.//span[normalize-space(.)='Next'] "
        "or @aria-label='Review your application' or @aria-label='Submit application']]"
    )

    class FakeDriver:
        def find_elements(self, by, locator):
            return [modal] if locator == step_dialog_xpath else []

    assert bot.visible_easy_apply_modal(FakeDriver()) is modal


def test_visible_easy_apply_modal_detects_apply_header_without_dialog_role(bot):
    modal = FakeElement()
    apply_container_xpath = (
        "//h2[starts-with(normalize-space(.), 'Apply to ')]/ancestor::*["
        ".//button[.//span[normalize-space(.)='Next'] "
        "or @aria-label='Review your application' or @aria-label='Submit application']][1]"
    )

    class FakeDriver:
        def find_elements(self, by, locator):
            return [modal] if locator == apply_container_xpath else []

    assert bot.visible_easy_apply_modal(FakeDriver()) is modal


def test_unknown_experience_requirement_does_not_skip_job(bot, monkeypatch):
    monkeypatch.setattr(bot, "read_job_description_text", lambda: "Build reliable services and developer tooling.")
    monkeypatch.setattr(bot, "current_experience", 5)
    monkeypatch.setattr(bot, "security_clearance", True)
    monkeypatch.setattr(bot, "require_visa", "No")
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    _description, experience, skip, reason, _message = bot.get_job_description()

    assert experience == 0
    assert skip is False
    assert reason is None


def test_experience_uses_job_requirement_instead_of_company_expertise(bot, monkeypatch):
    description = (
        "With 10 years of deep expertise, we build automation tools and solve "
        "high-impact database challenges.\n"
        "We are looking for an Associate Software Developer with 1–2 years of "
        "experience in software development.\n"
        "Experience: 1–2 Years."
    )
    monkeypatch.setattr(bot, "read_job_description_text", lambda: description)
    monkeypatch.setattr(bot, "current_experience", 1)
    monkeypatch.setattr(bot, "security_clearance", True)
    monkeypatch.setattr(bot, "require_visa", "No")
    monkeypatch.setattr(bot, "did_masters", False)
    monkeypatch.setattr(bot, "find_bad_word", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    _description, experience, skip, reason, _message = bot.get_job_description()

    assert experience == 1
    assert skip is False
    assert reason is None


def test_more_than_a_year_of_experience_is_detected_without_company_years(bot, monkeypatch):
    description = (
        "With 10 years of company expertise.\n"
        "Has more than a year of relevant work experience."
    )
    monkeypatch.setattr(bot, "read_job_description_text", lambda: description)
    monkeypatch.setattr(bot, "current_experience", 1)
    monkeypatch.setattr(bot, "security_clearance", True)
    monkeypatch.setattr(bot, "require_visa", "No")
    monkeypatch.setattr(bot, "did_masters", False)
    monkeypatch.setattr(bot, "find_bad_word", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    _description, experience, skip, reason, _message = bot.get_job_description()

    assert experience == 1
    assert skip is False
    assert reason is None


def test_easy_apply_step_clicks_visible_next_button(bot, monkeypatch):
    next_button = FakeElement(text="Next")
    lookups = []

    def find_visible(modal, xpath, timeout):
        lookups.append(xpath)
        if xpath == bot.review_button_xpath:
            raise TimeoutException("Review is not available on this page")
        return next_button

    monkeypatch.setattr(bot, "wait_for_displayed", find_visible)
    monkeypatch.setattr(bot, "scroll_to_view", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "buffer", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "print_lg", lambda *args, **kwargs: None)

    assert bot.click_easy_apply_step(FakeElement()) is True
    assert next_button.clicked
    assert lookups == [bot.review_button_xpath, bot.next_button_xpath]
    assert bot.next_button_xpath == ".//button[.//span[normalize-space(.)='Next']]"


def test_easy_apply_step_reports_when_no_next_or_review_button(bot, monkeypatch):
    def no_visible_button(modal, xpath, timeout):
        raise TimeoutException("No visible step button")

    monkeypatch.setattr(bot, "wait_for_displayed", no_visible_button)

    assert bot.click_easy_apply_step(FakeElement()) is False


# ------------------------------- M: the no-submit flag -----------------------------
def test_stop_before_submit_setting_is_always_defined(bot):
    assert isinstance(bot.stop_before_submit, bool)

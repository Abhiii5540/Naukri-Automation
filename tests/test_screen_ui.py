"""Local browser contract. No account, no network and no side effects outside fixtures."""
import os
import sys
import unittest

from playwright.sync_api import sync_playwright

from naukri.screen_ui import advance

ID = "111122223333"
URL = "https://www.naukri.com/job-listings-java-acme-" + ID
PROFILE = {"_job_id": ID, "total_years": 3.5, "skill_years": {"Java": 3.5},
           "official_notice_days": 90, "serving_notice": False, "offer_in_hand": True}
JAVA = "How many years of experience do you have in Java?"
OFFER = "Do you have an offer in hand?"
TEXT = '<textarea></textarea><button onclick="window.record()">Send</button>'
QUICK = '<button onclick="window.record()">Yes</button><button onclick="window.record()">No</button>'


class ChatScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        channel = os.environ.get("NAUKRI_BROWSER_CHANNEL") or ("chrome" if sys.platform == "win32" else None)
        cls.browser = pw.chromium.launch(channel=channel)
        cls.addClassCleanup(cls.browser.close)
        cls.ctx = cls.browser.new_context(offline=True, service_workers="block")
        cls.addClassCleanup(cls.ctx.close)
        cls.ctx.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<main></main>"))

    def fixture(self, question=JAVA, body=TEXT, *, url=URL, root="chatbot", attrs=""):
        page = self.ctx.new_page()
        self.addCleanup(page.close)
        page.set_default_timeout(2000)
        page.goto(url)
        page.set_content(f"""
        <div class="{root}" {attrs}>
            <div class="botMsg_botMsg__x">{question}</div>
            {body}
        </div>
        <button onclick="window.wrong++">Submit</button>
        <script>
          window.wrong=0; window.answers=[];
          window.record=()=>answers.push(document.querySelector('textarea, input:checked, select')?.value ||
              document.querySelector('[contenteditable]')?.innerText || document.activeElement.innerText);
        </script>
        """)
        return page

    def test_uses_a_whole_answer_that_fits_and_never_pastes_it_in_numeric_fields(self):
        q = "How do you use AI in your daily work?"
        profile = dict(PROFILE,examples={"ai_daily":["I use an assistant for test drafts and review each result.",
                                                    "I review AI test drafts."]})
        page = self.fixture(q, TEXT.replace("<textarea>",'<textarea maxlength="28">'))
        self.assertEqual(advance(page,profile),("sent",q))
        self.assertEqual(page.evaluate("answers"),["I review AI test drafts."])
        for field in ('<textarea maxlength="7"></textarea>', '<input type="number">'):
            page = self.fixture(q,field+'<button onclick="record()">Send</button>')
            self.assertEqual(advance(page,profile),("review",q))
            self.assertEqual(page.evaluate("answers"),[])

    def test_sends_once_and_never_clicks_outside_widget(self):
        page = self.fixture()
        self.assertEqual(advance(page, PROFILE), ("sent", JAVA))
        self.assertEqual(advance(page, PROFILE), ("waiting", JAVA))
        self.assertEqual(page.evaluate("[answers,wrong]"), [["3.5"], 0])

    def test_editable_with_icon_and_previous_turn(self):
        body = (f'<span class="botMsg_botMsg__x">{JAVA}</span>'
                '<div contenteditable="true"></div>'
                '<div class="chatbot_SendButton__x" style="height:20px" onclick="window.record()"></div>')
        page = self.fixture("Greetings!", body, root="chatbot_ChatbotWrapper__x")
        self.assertEqual(advance(page, PROFILE), ("sent", JAVA))
        self.assertEqual(page.evaluate("answers"), ["3.5"])

    def drawer(self):
        page = self.fixture(root="chatbot_Drawer__v chatbot_right__v", body="", question="")
        page.locator(".chatbot_Drawer__v").evaluate("""el => el.innerHTML = `
          <div class="chatbot_DrawerContentWrapper__a">
            <div class="chatbot_Nav__a"><div class="crossIcon chatBot chatBot-ic-cross"></div></div>
            <div class="chatbot_MessageContainer__a"><ul class="list">
              <li class="botLogo chatbot_ListItem__a"><div class="chipMsg">Intro</div></li>
              <li class="botItem chatbot_ListItem__a"><div class="botMsg msg">Hi</div></li>
              <li class="botItem chatbot_ListItem__a"><div class="botMsg msg">How many years of experience do you have in Java?</div></li>
              <li class="botItem loader chatbot_ListItem__a"><span class="_chatBotdot">...</span></li>
            </ul></div>
            <div class="footerWrapper"><div class="footerInputBoxWrapper">
              <div class="chatbot_SendMessageContainer__a">
                <div class="chatbot_InputContainer__a inputContainer-focus"><div class="textAreaWrapper">
                    <div class="textArea" contenteditable="true"></div>
                </div></div>
                <div class="sendMsgbtn_container__a"><div class="send disabled" style="height:32px"
                  onclick="window.record()"><div class="sendMsg"></div></div></div>
              </div>
            </div></div>
          </div>
          <div class="chatbot_loadMore__a"></div><div class="chatbot_Overlay__a show"></div>`""")
        return page

    def test_optional_skip_does_not_block_a_clear_text_answer(self):
        page = self.drawer()
        page.locator(".loader").evaluate("el=>el.remove()")
        page.locator(".textArea").evaluate("""el=>{
            el.oninput=()=>document.querySelector('.send').classList.remove('disabled');
            el.parentElement.insertAdjacentHTML('afterend',
                '<div class="chipsContainer"><div class="chatbot_Chips"><div class="chatbot_Chip chipItem" onclick="wrong++">Skip this question</div></div></div>');
        }""")
        self.assertEqual(advance(page, PROFILE), ("sent", JAVA))
        self.assertEqual(page.evaluate("[answers, wrong]"), [["3.5"], 0])

    def test_one_city_dropdown_picks_current_city(self):
        city = "Please select the city you are currently residing or willing to relocate to"
        page = self.fixture(city, """<select><option value="">Select</option>
            <option>Pune</option><option>Bengaluru</option></select>
            <button onclick="record()">Send</button>""")
        self.assertEqual(advance(page,dict(PROFILE, current_city="Bangalore", relocate_india=True)), ("sent",city))
        self.assertEqual(page.evaluate("answers"), ["Bengaluru"])

    def test_wrong_answer_format_does_not_send_pay(self):
        q = "what is your current salary and expected salary? (Short Answer)"
        page = self.fixture(q, QUICK + '<button onclick="wrong++">Skip this question</button>')
        self.assertEqual(advance(page,dict(PROFILE,current_lpa=10,expected_lpa=12)), ("review",q))
        self.assertEqual(page.evaluate("[answers, wrong]"), [[], 0])

    def test_drawer_waits_for_latest_question_then_enabled_send(self):
        page = self.drawer()
        self.assertEqual(advance(page, PROFILE)[0], "waiting")
        self.assertEqual(page.locator(".textArea").inner_text(), "")
        page.locator(".loader").evaluate("el=>el.remove()")
        page.locator(".textArea").evaluate("""el=>el.oninput=()=>setTimeout(
            ()=>document.querySelector('.send').classList.remove('disabled'), 1120)""")
        self.assertEqual(advance(page, PROFILE), ("sent", JAVA))
        self.assertEqual(advance(page, PROFILE)[0], "waiting")
        self.assertEqual(page.evaluate("answers"), ["3.5"])

    def test_drawer_labeled_save_button(self):
        page = self.drawer()
        page.locator(".loader").evaluate("el=>el.remove()")
        page.locator(".sendMsg").first.evaluate("node => node.textContent='Save'")
        page.locator(".textArea").evaluate("""el=>el.oninput=()=>document.querySelector('.send').classList.remove('disabled')""")
        self.assertEqual(advance(page, PROFILE), ("sent", JAVA))
        self.assertEqual(page.evaluate("answers"), ["3.5"])

    def test_drawer_no_click_while_send_stays_disabled(self):
        page = self.drawer()
        page.locator(".loader").evaluate("el=>el.remove()")
        self.assertEqual(advance(page, PROFILE), ("review", JAVA))
        self.assertEqual(page.evaluate("answers"), [])

    def test_drawer_never_answers_a_previous_message(self):
        page = self.drawer()
        page.locator(".loader").evaluate("el=>el.className='userItem chatbot_ListItem__a'")
        page.locator("._chatBotdot").evaluate("el=>el.remove()")
        self.assertEqual(advance(page, PROFILE)[0], "waiting")
        self.assertEqual(page.locator(".textArea").inner_text(), "")
        self.assertEqual(page.evaluate("answers"), [])

    def drawer_chips(self):
        page = self.drawer()
        page.locator('.loader').evaluate("el=>el.remove()")
        page.locator('.botMsg').last.evaluate('(el,t)=>el.innerText=t', OFFER)
        page.locator('.footerInputBoxWrapper').evaluate("""el=>el.innerHTML=`
            <div class="chipsContainer"><div class="chips">
                <div class="chatbot_Chips__v chatbot_ChipsInRow__v">
                   <div class="chatbot_Chip__v chipInRow chipItem" onclick="answers.push('No')">No</div>
                   <div class="chatbot_Chip__v chipInRow chipItem" onclick="answers.push('Yes')">Yes</div>
                </div>
            </div></div>
            <div class="sendMsgbtn_container visibility-hidden">
                <div class="send disabled" style="height:32px" onclick="window.wrong++">
                    <div class="sendMsg"></div>
                </div>
            </div>`""")
        return page

    def test_drawer_chips_one_answer_no_hidden_send(self):
        page = self.drawer_chips()
        self.assertEqual(advance(page, PROFILE), ("sent", OFFER))
        self.assertEqual(advance(page, PROFILE)[0], "waiting")
        self.assertEqual(page.evaluate("[answers,wrong]"), [["Yes"], 0])

    def test_drawer_chips_disabled_or_unknown_answer(self):
        page = self.drawer_chips()
        self.assertEqual(advance(page, {"_job_id": ID}), ("review", OFFER))
        page.locator(".chipItem").last.evaluate("el=>el.classList.add('disabled')")
        self.assertEqual(advance(page, PROFILE)[0], "review")
        self.assertEqual(page.evaluate("[answers,wrong]"), [[], 0])

    def test_drawer_chips_and_visible_send_ambiguous(self):
        page = self.drawer_chips()
        page.locator(".visibility-hidden").evaluate("el=>el.classList.remove('visibility-hidden')")
        self.assertEqual(advance(page, PROFILE)[0], "review")
        self.assertEqual(page.evaluate("[answers,wrong]"), [[], 0])

    def test_quick_reply_and_radio(self):
        first = self.fixture(OFFER, QUICK, url="https://www.naukri.com/myapply/saveApply?jobId=" + ID)
        self.assertEqual(advance(first, PROFILE), ("sent", OFFER))
        self.assertEqual(first.evaluate("answers"), ["Yes"])
        second = self.fixture("Are you currently serving notice period?", """
            <label><input name="status" type="radio" value="Yes">Yes</label>
            <label><input name="status" type="radio" value="No">No</label>
            <button onclick="window.record()">Next</button>""")
        self.assertEqual(advance(second, PROFILE)[0], "sent")
        self.assertEqual(second.evaluate("answers"), ["No"])

    def test_select_one_band(self):
        page = self.fixture(JAVA, """<select><option value="">Select</option>
            <option>0-2 years</option><option>3-5 years</option></select>
            <button onclick="window.record()">Send</button>""")
        self.assertEqual(advance(page, PROFILE)[0], "sent")
        self.assertEqual(page.evaluate("answers"), ["3-5 years"])

    def test_does_not_submit_changed_question(self):
        page = self.fixture(JAVA, """<textarea oninput="document.querySelector('.botMsg_botMsg__x').innerText='New?'"></textarea>
            <button onclick="window.wrong++">Send</button>""")
        self.assertIn(advance(page, PROFILE)[0], ("review", "waiting"))
        self.assertEqual(page.evaluate("wrong"), 0)

    def test_requires_exact_job_and_origin(self):
        for url in [URL.replace(".com", ".com.invalid"), URL + "3",
                    "https://www.naukri.com/myapply/saveApply?jobId=879554514112"]:
            with self.subTest(url=url):
                page = self.fixture(url=url)
                self.assertEqual(advance(page, PROFILE)[0], "review")
                self.assertEqual(page.locator("textarea").input_value(), "")
                self.assertEqual(page.evaluate("answers"), [])

    def test_no_consent_external_target_or_ambiguous_input(self):
        for body in ['<input type=checkbox>Accept' + TEXT, '<input type=text>' + TEXT,
                     '<input type=email>' + TEXT,
                     '<form action="https://other.invalid/">' + TEXT + '</form>',
                     TEXT.replace("<button", '<button formaction="https://other.invalid/"'),
                     '<button>Submit</button>' + TEXT, '<span>I agree to terms</span>' + TEXT]:
            with self.subTest(body=body):
                page = self.fixture(body=body)
                self.assertEqual(advance(page, PROFILE)[0], "review")
                self.assertEqual(page.locator("textarea").input_value(), "")
                self.assertEqual(page.evaluate("answers"), [])

    LOCATIONS = "Which of these locations are you willing to relocate to?"
    CURRENT_OR_MOVE = "Please select the city you are currently residing or willing to relocate to"
    CITY_PROFILE = dict(PROFILE, relocate_india=True, current_city="Bangalore", work_cities=["Pune"])
    BOXES = """
        <label><input name="locations" type="checkbox" value="Pune">Pune</label>
        <input id="city" name="locations" type="checkbox" value="Bengaluru"><label for="city">Bengaluru</label>
        <button onclick="window.answers.push([...document.querySelectorAll('input:checked')].map(c=>c.value))">Send</button>"""

    def test_limited_relocation_cities_do_not_include_other_approved_work_cities(self):
        from naukri.screen_ui import location_choices
        profile = dict(self.CITY_PROFILE, preferred_move_only=True, work_cities=["Bengaluru","Pune","Noida"],
                       relocation_cities=["Bengaluru","Gurugram","Noida","Delhi","Hyderabad"])
        cities = ["Pune","Bangalore","Gurgaon/Gurugram","Noida","New Delhi","Hyderabad","Chennai"]
        self.assertEqual(location_choices(self.LOCATIONS,profile,cities), [1,2,3,4,5])
        self.assertEqual(location_choices(self.CURRENT_OR_MOVE,profile,cities), [1])
        self.assertEqual(location_choices(self.CURRENT_OR_MOVE,profile,["Chennai","Pune"]), [1])
        self.assertEqual(location_choices(self.CURRENT_OR_MOVE,profile,["Chennai"]), [])
        self.assertEqual(location_choices("Preferred Location",profile,cities), [1])
        page = self.fixture(self.LOCATIONS, self.BOXES)
        self.assertEqual(advance(page, profile), ("sent",self.LOCATIONS))
        self.assertEqual(page.evaluate("answers"), [[ "Bengaluru" ]])
        self.assertEqual(advance(page, profile)[0], "waiting")
        page = self.fixture(self.CURRENT_OR_MOVE,self.BOXES.replace("Pune","I accept terms"))
        self.assertEqual(advance(page,profile)[0],"review")
        self.assertEqual(page.evaluate("answers"),[])

    def test_city_checkboxes_only_with_willingness_or_current_residence(self):
        page = self.fixture(self.LOCATIONS, self.BOXES)
        self.assertEqual(advance(page, PROFILE), ("review", self.LOCATIONS))
        self.assertEqual(advance(page, self.CITY_PROFILE), ("sent", self.LOCATIONS))
        self.assertEqual(advance(page, self.CITY_PROFILE)[0], "waiting")
        self.assertEqual(page.evaluate("[answers,wrong]"), [[["Pune","Bengaluru"]],0])
        page = self.fixture(self.CURRENT_OR_MOVE, self.BOXES)
        self.assertEqual(advance(page, dict(PROFILE, current_city="Bangalore"))[0], "sent")
        self.assertEqual(page.evaluate("answers"), [["Bengaluru"]])

    def test_city_multi_select_and_aria_checks(self):
        page = self.fixture(self.LOCATIONS, """
          <select multiple><option>Hyderabad</option><option>Chennai</option></select>
          <button onclick="answers.push(Array.from(document.querySelector('select').selectedOptions,o=>o.text))">Send</button>""")
        self.assertEqual(advance(page, self.CITY_PROFILE), ("sent", self.LOCATIONS))
        self.assertEqual(page.evaluate("answers"), [["Hyderabad","Chennai"]])
        other = self.fixture(self.CURRENT_OR_MOVE, """
          <div role="checkbox" aria-checked="false" onclick="this.setAttribute('aria-checked','true')">Pune</div>
          <div role="checkbox" aria-checked="false" onclick="this.setAttribute('aria-checked','true')">Noida</div>
          <button onclick="answers.push(document.querySelector('[aria-checked=true]').innerText)">Send answer</button>""")
        self.assertEqual(advance(other, self.CITY_PROFILE)[0], "sent")
        self.assertEqual(other.evaluate("answers"), ["Pune"])

    def test_city_controls_reject_other_questions_consent_or_ambiguous_destinations(self):
        for q,body in [
                ("Select where you currently live", self.BOXES),
                (self.LOCATIONS, self.BOXES.replace("Bengaluru","Chennai and Dubai")),
                (self.LOCATIONS, self.BOXES.replace("Bengaluru","Pune")),
                (self.LOCATIONS, self.BOXES + '<label><input type=checkbox>Subscribe</label>'),
                (self.LOCATIONS, self.BOXES + '<div>I agree to the terms</div>'),
                (self.LOCATIONS, self.BOXES.replace('name="locations"', 'name="consent"')),
                (self.LOCATIONS, self.BOXES + '<input type="checkbox" hidden>'),
                (self.LOCATIONS, self.BOXES + '<textarea></textarea>'),
                (self.LOCATIONS, self.BOXES.replace('name="locations"', 'disabled name="locations"', 1)),
                (self.LOCATIONS, self.BOXES.replace('<button', '<button data-url="https://outside.invalid"')),
                (self.LOCATIONS, self.BOXES.replace("Send", "Accept")),
                (self.LOCATIONS, self.BOXES.replace("Send", "Submit"))]:
            with self.subTest(q=q,body=body):
                page = self.fixture(q,body)
                self.assertEqual(advance(page, self.CITY_PROFILE)[0], "review")
                self.assertEqual(page.locator("input:checked").count(),0)
                self.assertEqual(page.evaluate("[answers,wrong]"), [[],0])

    def test_city_group_never_resets_answers_or_sends_after_change(self):
        page = self.fixture(self.LOCATIONS, self.BOXES.replace("type=", "checked type=", 1))
        self.assertEqual(advance(page, self.CITY_PROFILE)[0],"review")
        self.assertEqual(page.locator("input:checked").count(),1)
        self.assertEqual(page.evaluate("answers"),[])
        page = self.fixture(self.LOCATIONS, self.BOXES)
        page.locator("input").first.evaluate("""e => e.onchange=()=>{
            document.querySelector('.botMsg_botMsg__x').innerText='New question?'
        }""")
        self.assertEqual(advance(page, self.CITY_PROFILE)[0],"review")
        self.assertFalse(page.locator("#city").is_checked())
        self.assertEqual(page.evaluate("[answers,wrong]"), [[],0])

    def test_unknown_skill_and_prefilled_value_left_to_user(self):
        page = self.fixture(JAVA.replace("Java", "Kotlin"))
        self.assertEqual(advance(page, PROFILE)[0], "review")
        self.assertEqual(page.locator("textarea").input_value(), "")
        other = self.fixture(body=TEXT.replace("</textarea>", "1</textarea>"))
        self.assertEqual(advance(other, PROFILE)[0], "review")
        self.assertEqual(other.locator("textarea").input_value(), "1")

    def test_unchanged_question_on_same_job_after_multiple_turns(self):
        page = self.fixture()
        self.assertEqual(advance(page, PROFILE)[0], "sent")
        page.locator(".chatbot").evaluate("(el,s) => el.innerHTML=s",
            f'<div class="question">{OFFER}</div>{QUICK}')
        self.assertEqual(advance(page, PROFILE)[0], "sent")
        self.assertEqual(page.evaluate("answers"), ["3.5", "Yes"])
        page.locator(".chatbot").evaluate("(el,s) => el.innerHTML=s",
            f'<div class="question">{JAVA}</div>{TEXT}')
        self.assertEqual(advance(page, PROFILE)[0], "waiting")
        self.assertEqual(page.evaluate("answers"), ["3.5", "Yes"])

    def test_wrong_bot_or_other_dialog(self):
        page = self.fixture(root="unsolicited-dialog")
        self.assertEqual(advance(page, PROFILE)[0], "review")
        self.assertEqual(page.evaluate("answers"), [])
        other = self.fixture(attrs='data-job-id="905589999888"')
        self.assertEqual(advance(other, PROFILE)[0], "review")
        self.assertEqual(other.evaluate("answers"), [])


if __name__ == "__main__":
    unittest.main()

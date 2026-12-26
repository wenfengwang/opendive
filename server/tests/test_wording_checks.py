import pytest

from public_data.wording_checks import faults, lost_words, names, names_gone, refused, tidy


def task(goal, lang="en", typed=(), names=()):
    return {"goal": goal, "typed": list(typed), "names": list(names), "lang": lang}


@pytest.mark.parametrize(
    ("goal", "typed", "reason"),
    [
        ("Send the report to ann.lee@example.com", [], "personal details"),
        ("Pay with the card ending in 4821", [], "personal details"),
        ("Log in to the forum", ["hunter", "password"], "a password is typed"),
        ("Open https://example.com/a/b?c=1", [], "has to be spelled out"),
        ("Enter #1f2e3d as the color", [], "has to be spelled out"),
        ("Type jdjsdksa in the first cell", ["jdjsdksa"], "has to be spelled out"),
        ("Show rows where the value is <5", [], "has a sign that gets lost"),
        ("Write an article", ["One\nTwo\nThree"], "a long text is typed that the goal does not give"),
        ("Rename 2024-10-05.png to Bahnschrift and save it on 12 March 2026", ["Bahnschrift"], None),
    ],
)
def test_tasks_nobody_should_or_could_say_aloud_are_refused(goal, typed, reason):
    assert refused(task(goal, typed=typed)) == reason


def test_a_request_that_says_everything_has_no_faults():
    english = task("Set the font size to 14 and make the title bold in Word", names=["Word"])
    assert faults(english, "In Word, set the font size to 14 and make the title bold.") == []
    mandarin = task("Set the font size to 14 and make the title bold in Word", "zh", names=["Word"])
    assert faults(mandarin, "在 Word 里把字号改成 14，标题加粗。") == []
    assert faults(mandarin, "在 Word 里把字号改成十四，标题加粗。") == []


@pytest.mark.parametrize(
    ("goal", "said", "fault"),
    [
        ("Set the font size to 14", "Set the font size.", "these numbers from the note are missing or wrong: 14"),
        ("Set the font size to 14", "Set the font size to 14 on page 3.", "these numbers are not in the note: 3"),
        ("Open the file", "Open the file in Photoshop.", "these names are not in the note, leave them out: Photoshop"),
        ("Make the left border red", "Make the border red.", "nothing in it says: left"),
        ("Open the file", "Please open the file.", 'no "please", "thank you" or "could you"'),
        ("Open the file", "Open the файл.", "nobody can read this aloud: write out 'ф' in 'файл' the way it is said"),
    ],
)
def test_faults_name_what_is_missing_wrong_or_new(goal, said, fault):
    assert fault in faults(task(goal), said)


def test_a_name_in_quotation_marks_has_to_stay():
    given = task('Create a folder named "Blue Hill" on the desktop', "zh", names=["Blue Hill"])
    assert faults(given, "在桌面新建一个文件夹，叫 Blue Hill。") == []
    assert faults(given, "在桌面新建一个文件夹，叫蓝山。") == ["这些字要一字不差地说到：Blue Hill"]


def test_times_and_dates_may_be_said_in_another_way():
    given = task("Book a table for 7:30 PM on 11 January", "zh")
    assert faults(given, "订 1 月 11 日晚上 7 点半的位子。") == []
    assert faults(given, "订 1 月 11 日晚上 8 点半的位子。") == ["说明里的数字没说到或说错了：7", "说明里没有这些数字：8"]


def test_list_numbers_are_no_numbers_to_say():
    assert faults(task("1. Open the file 2. Save it 3. Close it"), "Open the file, save it and close it.") == []


def test_names_and_words_that_are_gone():
    given = task("Open GitHub Desktop, then set Opacity to the lowest value", "zh")
    assert names(given["goal"]) == ["GitHub", "Desktop", "Opacity"]
    assert names_gone(given, "打开 GitHub Desktop，把不透明度调到最低。") == ["Opacity"]
    assert lost_words(given, "打开 GitHub Desktop，调一下 Opacity。") == ["lowest"]


def test_quotation_marks_and_brackets_are_not_heard():
    assert tidy('Open the "Sales" sheet (the second one), don\'t save \'it\'.') == "Open the Sales sheet the second one, don't save it."

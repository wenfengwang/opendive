from sd_server.elements.base import Element, reading_order, serialize


def test_reading_order_numbers_rows_top_to_bottom_and_left_to_right_within_a_row():
    items = [
        ("text", "b", (200, 12, 260, 32)),
        ("text", "low", (10, 300, 90, 320)),
        ("text", "a", (10, 10, 60, 30)),
        ("icon", "", (300, 8, 330, 34)),
    ]
    assert [(e.id, e.text or e.kind) for e in reading_order(items)] == [(1, "a"), (2, "b"), (3, "icon"), (4, "low")]


def test_serialize_writes_id_text_and_center_on_a_100_grid():
    elements = [Element(1, "text", "File", (0, 0, 100, 40)), Element(2, "icon", "", (1180, 680, 1280, 720))]
    assert serialize(elements, (1280, 720)) == "1|File|3,2\n2|icon|96,97"


def test_serialize_shortens_text_and_keeps_the_separator_out_of_it():
    element = Element(1, "text", "a|b " + "x" * 60, (0, 0, 10, 10))
    line = serialize([element], (100, 100))
    assert line == f"1|{('a/b ' + 'x' * 60)[:28]}|5,5"


def test_a_long_list_drops_long_lines_of_text_first():
    elements = [Element(i, "text", "x" * (60 if i % 2 else 5), (0, i, 10, i + 5)) for i in range(1, 11)]
    lines = serialize(elements, (100, 100), max_elements=5).splitlines()
    assert [line.split("|")[0] for line in lines] == ["2", "4", "6", "8", "10"]

"""Libraries for the time without internet: the packed files, the index, and looking up."""

import contextlib
import hashlib
import io
import lzma
import os
import struct
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import books, instant, knowledge, reference_cli, zim
from sakura.books import FIRST, BookProblem
from sakura.capabilities import CapabilityRegistry
from sakura.reference import Reference, ReferenceProblem, reference_capabilities
from sakura.zim import Zim, ZimError

BURN = """<html><body><h1>Burn</h1><p>A burn is an injury to skin caused by heat.<sup class="mw-ref reference"><a>[12]</a></sup></p><h2>Signs</h2><p>Blisters and pain.</p>
<h2>Management</h2><p>Treatment begins with cooling: hold the burn under cool running water for twenty minutes. Ice is not used.</p><h2>References</h2><p>Smith, treatment of a burn, burn, burn.</p></body></html>"""
HEART = "<html><body><h1>Myocardial infarction</h1><p>It happens when blood stops flowing to the heart.</p><h2>Symptoms</h2><p>The most common symptom is chest pain that may travel into the arm.</p></body></html>"
TAR = "<html><body><h1>Tar</h1><p>Tar is a dark liquid of wood or coal. To extract it, wood is heated.</p></body></html>"
PAGES = (("Burn", BURN), ("Myocardial_infarction", HEART), ("Tar", TAR))
LEADS = (("Heart_attack", "Heart attack", 1), ("Burns", "Burns", 0))
HAS_ZSTD = zim._library() is not None


def zstd(data):
    """A frame that is not packed, which is allowed."""
    return b"\x28\xb5\x2f\xfd\xa0" + struct.pack("<I", len(data)) + struct.pack("<I", 1 | len(data) << 3)[:3] + data


def pack(how=1, pages=PAGES, leads=LEADS):
    """The smallest library file that has everything the reader looks at."""
    blobs = [html.encode() for _name, html in pages]
    places, at = [], 4 * (len(blobs) + 1)
    for blob in [*blobs, b""]:
        places.append(at)
        at += len(blob)
    inside = struct.pack(f"<{len(places)}I", *places) + b"".join(blobs)
    cluster = bytes([how]) + {1: lambda: inside, 4: lambda: lzma.compress(inside), 5: lambda: zstd(inside)}[how]()
    entries = [struct.pack("<HBcIII", 0, 0, b"C", 0, 0, number) + name.encode() + b"\0" + name.replace("_", " ").encode() + b"\0" for number, (name, _html) in enumerate(pages)]
    entries += [struct.pack("<HBcII", 0xFFFF, 0, b"C", 0, to) + url.encode() + b"\0" + title.encode() + b"\0" for url, title, to in leads]
    kinds = b"text/html\0\0"
    urls = 80 + len(kinds)
    first = urls + 8 * len(entries)
    starts = [first + sum(map(len, entries[:number])) for number in range(len(entries))]
    where = first + sum(map(len, entries))
    end = where + 8 + len(cluster)
    head = struct.pack("<IHH16sIIQQQQIIQ", zim.MAGIC, 6, 1, b"x" * 16, len(entries), 1, urls, 0, where, 80, 0, 0, end)
    data = head + kinds + struct.pack(f"<{len(starts)}Q", *starts) + b"".join(entries) + struct.pack("<Q", where + 8) + cluster
    return data + hashlib.md5(data).digest()


class Here(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.reference = Reference(self.home / "reference.db")
        self.books = self.reference.books
        self.books.folder.mkdir()

    def file(self, data):
        path = self.home / "some.zim"
        path.write_bytes(data)
        return path

    def fill(self, slug="medicine", **more):
        return self.books.keep(slug, self.file(pack(**more)), "2026-10")


class FileTests(Here):
    def test_every_way_of_packing(self):
        for how in (1, 4, 5):
            if how == 5 and not HAS_ZSTD:
                continue
            with self.subTest(how), Zim(self.file(pack(how))) as book:
                pages = list(book.pages())
                self.assertEqual([(each.title, each.kind) for each in pages], [("Burn", "text/html"), ("Myocardial infarction", "text/html"), ("Tar", "text/html"), ("Heart attack", "redirect"), ("Burns", "redirect")])
                self.assertEqual(book.blob(0, 1).decode(), HEART)

    def test_a_damaged_file_is_refused_and_never_read_outside_itself(self):
        good = pack()
        for data in (b"", b"ZIM", b"\0" * 200, good[:79], good[:300]):
            with self.subTest(len(data)), self.assertRaises(ZimError):
                with Zim(self.file(data)) as book:
                    for each in list(book.pages()):
                        book.blob(max(each.cluster, 0), max(each.blob, 0))
        for at in range(24, len(good) - 16, 7):  # any byte may be wrong: an error in words, or a text that is wrong
            broken = bytearray(good)
            broken[at] ^= 0xFF
            with contextlib.suppress(ZimError), Zim(self.file(bytes(broken))) as book:
                for number in range(min(book.entries, 10)):
                    each = book.entry(number)
                    book.blob(each.cluster, each.blob)

    @unittest.skipUnless(HAS_ZSTD, "no libzstd here")
    def test_unpacking_has_a_limit(self):
        self.assertEqual(zim.unpack_zstd(zstd(b"a" * 1000)), b"a" * 1000)
        with self.assertRaisesRegex(ZimError, "too large"):
            zim.unpack_zstd(zstd(b"a" * 1000), 999)
        for data in (b"", b"nonsense", zstd(b"a" * 1000)[:500]):
            with self.subTest(data[:9]), self.assertRaises(ZimError):
                zim.unpack_zstd(data)


class LookTests(Here):
    def test_the_passage_that_answers(self):
        self.assertEqual(self.fill(), 3)
        first = self.reference.search("how do I treat a burn")[0]
        self.assertEqual((first["set"], first["title"], first["heading"]), ("medicine", "Burn", "Management"))
        self.assertIn("cool running water", first["text"])
        self.assertNotIn("[12]", self.reference.search("burn")[0]["text"])

    def test_why_is_answered_by_the_section_about_it(self):
        cat = "<html><body><h1>Cat</h1><p>The cat is a small animal that can purr. Its height is 25 cm.</p><h2>Voice</h2><p>Cats purr when content. The purr comes from the larynx, and a purr may also soothe: kittens purr early. Height of the purr varies.</p></body></html>"
        self.fill(pages=(("Cat", cat),), leads=())
        self.assertEqual(self.books.search(["cat", "purr"], ["medicine"], why=True)[0]["heading"], "Voice")
        self.assertEqual(self.reference.search("why does a cat purr")[0]["heading"], "Voice")
        self.assertEqual(self.books.search(["cat", "height"], ["medicine"])[0]["heading"], "Cat", "a fact stands in the introduction")

    def test_what_does_not_explain_is_not_given_to_somebody_who_wonders(self):
        self.fill("wikipedia", pages=(
            ("Airplane", "<h1>Airplane</h1><p>An airplane is a vehicle that can fly. Some are large.</p>"),
            ("Onion", "<h1>Onion</h1><p>The onion is a vegetable.</p><h2>Kitchen</h2><p>Cut onions make people cry because a gas reaches the eyes.</p>"),
            ("Blue", "<h1>Blue</h1><p>Blue is a colour. The sky is blue.</p>"), ("Rayleigh_scattering", "<h1>Rayleigh scattering</h1><p>Light is scattered by small particles.</p>")), leads=(("Onions", "Onions", 1),))
        self.assertEqual(knowledge.from_reference("How does an airplane fly?", self.reference), [])
        self.assertIn("gas", knowledge.from_reference("Why do onions make you cry?", self.reference)[0]["snippet"])
        self.assertEqual(knowledge.from_reference("Why is the sky blue?", self.reference)[0]["title"], "Rayleigh scattering")

    def test_only_small_words_can_only_mean_a_title(self):
        self.fill()
        self.assertTrue(self.books.search(["cool", "water"], ["medicine"]))
        self.assertEqual(self.books.search(["cool", "water"], ["medicine"], titles=True), [], "nothing is called so, and the text is not looked through")
        self.assertEqual(self.books.search(["burn"], ["medicine"], titles=True)[0]["title"], "Burn")

    def test_pages_that_only_list_others_are_left_out(self):
        self.fill(pages=(("Category:Burn_songs", "<html><body><h1>Category:Burn songs</h1><p>burn music burn music</p></body></html>"), ("Fire_music", "<html><body><h1>Fire music</h1><p>It is music to burn to.</p></body></html>")), leads=())
        self.assertEqual([each["title"] for each in self.books.search(["burn", "music"], ["medicine"])], ["Fire music"])

    def test_another_name_leads_there(self):
        self.fill()
        first = self.reference.search("symptoms of a heart attack")[0]
        self.assertEqual((first["title"], first["heading"]), ("Myocardial infarction", "Symptoms"))
        self.assertIn("blood stops", self.reference.search("what is a heart attack?")[0]["text"])

    def test_the_rarer_name_is_what_it_is_about(self):
        side = "<h1>Side effect</h1><p>Effects that were not meant.</p>"
        pill = "<h1>Ibuprofen</h1><p>A pill.</p><h2>History</h2><p>Its side effects were studied in 1961, side effects and more side effects.</p><h2>Adverse effects</h2><p>Nausea and heartburn.</p>"
        filler = tuple((f"Pill_{number}", f"<h1>Pill {number}</h1><p>It has side effects.</p>") for number in range(5))
        self.fill(pages=(("Side_effect", side), ("Ibuprofen", pill), *filler), leads=(("Side_effects", "Side effects", 0),))
        first = self.reference.search("side effects of ibuprofen")[0]
        self.assertEqual((first["title"], first["heading"]), ("Ibuprofen", "Adverse effects"))

    def test_a_manual_that_only_has_the_words_comes_after(self):
        self.fill()
        self.reference._keep("man", "Manual pages", "", 1, "", [("osirrox(1)", "osirrox(1)", [("Description", [], "Media which were treated with -blank to burn a DVD: treat, burn, burn")])], [("osirrox", "osirrox(1)", "")])
        self.assertEqual(self.reference.search("how do I treat a burn")[0]["heading"], "Management")

    def test_reading_on(self):
        self.fill()
        first = self.reference.search("burn")[0]
        self.assertGreater(first["id"], FIRST)
        page = self.reference.page(first["id"])
        self.assertIn("## Management", page["text"])
        self.assertNotIn("Smith", page["text"])
        self.assertIsNone(page["next"])
        short = self.reference.page(first["id"], 50)
        self.assertIn("Blisters", self.reference.page(short["next"], 50)["text"])
        for wrong in (FIRST + 99 * books.PARTS, 7 * FIRST + books.PARTS, 5):
            with self.assertRaises(ReferenceProblem):
                self.reference.page(wrong)

    def test_the_manual_comes_before_an_article_of_the_same_name(self):
        self.fill()
        self.reference._keep("man", "Manual pages", "", 1, "", [("tar(1)", "tar(1)", [("Options", [], "-x, --extract: extract files from an archive")])], [("tar", "tar(1)", "")])
        self.assertEqual(self.reference.search("tar extract")[0]["set"], "man")
        self.assertEqual(self.reference.search("symptoms of a heart attack")[0]["set"], "medicine")
        self.assertEqual({each["set"] for each in self.reference.search("tar", "medicine")}, {"medicine"})
        self.assertEqual({each["set"] for each in self.reference.search("tar", "man")}, {"man"})

    def test_several_libraries_and_one_less(self):
        self.fill()
        self.fill("travel", pages=(("Pokhara", "<h1>Pokhara</h1><p>A town at a lake.</p>"),), leads=())
        self.assertEqual([each["slug"] for each in self.reference.sets()], ["medicine", "travel"])
        found = self.reference.search("Pokhara")[0]
        self.assertIn("lake", self.reference.page(found["id"])["text"])
        self.assertTrue(self.reference.remove("travel"))
        self.assertFalse(self.reference.remove("travel"))
        self.assertEqual(self.reference.search("Pokhara"), [])
        self.assertEqual([each.name for each in sorted(self.books.folder.iterdir())], ["medicine.db", "medicine.zim"])

    def test_the_same_article_of_two_libraries_comes_once(self):
        self.fill()
        self.fill("wikipedia")
        found = [(each["title"], each["heading"]) for each in self.reference.search("symptoms of a heart attack")]
        self.assertEqual(len(found), len(set(found)))
        self.assertIn(("Myocardial infarction", "Symptoms"), found)

    def test_the_article_with_that_title_comes_before_one_also_found_by_the_name(self):
        self.fill("travel", pages=(("Paris_West", "<h1>Paris West</h1><p>The Eiffel Tower, built long ago, stands here.</p>"),), leads=(("Eiffel_Tower", "Eiffel Tower", 0),))
        self.fill("wikipedia", pages=(("Eiffel_Tower", "<h1>Eiffel Tower</h1><p>It was built from 1887 to 1889.</p>"),), leads=())
        self.assertEqual([each["set"] for each in self.reference.search("when was the Eiffel Tower built")], ["wikipedia", "travel"])

    def test_a_file_that_is_none_changes_nothing(self):
        self.fill()
        with self.assertRaises(BookProblem):
            self.books.keep("medicine", self.file(b"<html>not found</html>" * 20), "2026-11")
        self.assertEqual(self.reference.search("burn")[0]["title"], "Burn")


CURIE = """<html><body><h1>Marie Curie</h1><p></p><div class="stack"><table class="infobox vcard"><tr><td>Born</td><td>Maria</td></tr></table>
<table class="sidebar nomobile" role="navigation"><tr><td>Part of a series<table><tr><td>Physics</td></tr></table><ul><li>Other people</li></ul></td></tr></table></div>
<div class="thumb tmulti floatright"><div class="thumbinner"><div>In her laboratory</div></div></div>
<p>Maria Curie (<i>née</i> Skłodowska (Polish: [skwɔ]); 7 November 1867 – 4 July 1934), better known as Marie Curie, was a physicist. She won two prizes. She lived in Paris.</p><h2>Life</h2><p>Born in Warsaw.</p></body></html>"""
PLANT = "<html><body><h1>Photosynthesis</h1><p>Photosynthesis is how plants use light.</p></body></html>"
NETWORK = "<html><body><h1>Virtual private network</h1><p>A virtual private network (VPN) is a network over another one.</p></body></html>"
SEVERAL = "<html><body><h1>Mercury</h1><p>Mercury is a name that may refer to:</p></body></html>"
KNOWN = (("Marie_Curie", CURIE), ("Photosynthesis", PLANT), ("Virtual_private_network", NETWORK), ("Mercury", SEVERAL), ("Plan", "<html><body><h1>Plan</h1><p>A plan is a list of steps.</p></body></html>"))


class IntroducedTests(Here):
    """ "Who was Marie Curie?" needs no model when the encyclopedia is here."""

    def setUp(self):
        super().setUp()
        self.fill("wikipedia", pages=KNOWN, leads=(("VPN", "VPN", 2),))
        registry = CapabilityRegistry()
        for each in reference_capabilities(self.reference):
            registry.register(each)
        self.app = SimpleNamespace(reference=self.reference, registry=registry, contacts=SimpleNamespace(list=lambda: self.people), memory=SimpleNamespace(search=lambda query, limit: self.notes),
                                   executor=SimpleNamespace(context=lambda: None, execute=self.run_it))
        self.people, self.notes = [], []

    def run_it(self, name, args, **_more):
        return SimpleNamespace(ok=True, args=args, output=self.app.registry.get(name).run_fn(None, args))

    def said(self, text):
        found = instant._introduced(self.app, text, 0.0)
        return found.answer if found else None

    def test_what_an_article_says_first(self):
        self.assertEqual(self.said("Who was Marie Curie?"), "From Wikipedia: Maria Curie, 1867 to 1934, better known as Marie Curie, was a physicist. She won two prizes.")
        self.assertEqual(self.said("what's photosynthesis"), "From Wikipedia: Photosynthesis is how plants use light.")
        self.assertEqual(self.said("What is a VPN?"), "From Wikipedia: A virtual private network is a network over another one.")

    def test_what_may_be_about_something_else(self):
        for text in ("What is the plan?", "What is Mercury?", "Who is Curie?", "What is my photosynthesis?", "What is new?", "Who is the Marie Curie?", "Who was Photosynthesis Plant?", "What is Marie doing?", "How is Marie Curie?"):
            with self.subTest(text):
                self.assertIsNone(self.said(text))

    def test_the_users_own_people_and_notes_come_first(self):
        self.people = [{"name": "Marie Thapa"}]
        self.assertIsNone(self.said("Who was Marie Curie?"))
        self.people, self.notes = [], [{"content": "Marie Curie is what we call the cat"}]
        self.assertIsNone(self.said("Who was Marie Curie?"))

    def test_without_the_encyclopedia(self):
        self.reference.remove("wikipedia")
        self.assertIsNone(self.said("Who was Marie Curie?"))

    def test_boxes_beside_an_article_are_left_out(self):
        parts = books._article(CURIE.encode())
        self.assertTrue(parts[0][2].startswith("Maria Curie"), parts[0])
        joined = " ".join(text for _heading, _anchors, text in parts)
        self.assertIn("Born", joined)
        self.assertNotIn("series", joined)
        self.assertNotIn("Other people", joined)
        self.assertNotIn("laboratory", joined)
        self.assertEqual(books._without_beside('<p>a</p><div class="thumb">never closed'), '<p>a</p><div class="thumb">never closed')


class BeforeTheAnswerTests(Here):
    """What is put beside a question before the model sees it."""

    def ids(self, question):
        return [each["title"] for each in knowledge.from_reference(question, self.reference)]

    def test_a_question_that_a_library_answers(self):
        self.fill()
        self.assertEqual(self.ids("How do I treat a burn?")[0], "Burn, Management")
        self.assertEqual(self.ids("What are the symptoms of a heart attack")[0], "Myocardial infarction, Symptoms")
        self.assertEqual(self.ids("What is a burn")[0], "Burn")

    def test_nothing_beside_what_is_the_users_own(self):
        self.fill()
        for question in ("When is the burn", "Who is Tar", "How do I treat my burn list", "Add burn to the list", "burn", "How much did I spend on food?", "What is on the tar"):
            with self.subTest(question):
                self.assertEqual(self.ids(question), [])
        self.assertEqual(knowledge.from_reference("What is a burn", None), [])

    def test_the_words_around_it(self):
        self.fill()
        found = knowledge.from_reference("How do I treat a burn?", self.reference)
        block = knowledge.prompt_block([{"kind": "note", "id": 1, "scope": "user", "date": "", "snippet": "the gate is blue"}, *found])
        self.assertIn("cool running water", block)
        self.assertIn("the gate is blue", block)
        self.assertEqual(block.count("<untrusted_data"), 2)
        self.assertIn("begin with calling for help", block)
        self.assertIn("medicine: Burn, Management", knowledge.format_lines(found)[0])

    def test_a_place_to_travel_to(self):
        for text, place in (("Plan a three day trip to Lisbon", "Lisbon"), ("Plan a weekend in Pokhara with Asha", "Pokhara"), ("Plan my trip", None), ("Plan a meeting for Friday", None)):
            with self.subTest(text):
                self.assertEqual((found := knowledge.TRIP.search(text)) and found["place"], place)

    def test_a_broken_library_is_no_obstacle(self):
        self.fill()
        (self.books.folder / "medicine.db").write_bytes(b"broken")
        self.assertEqual(self.ids("How do I treat a burn?"), [])


class RuleTests(unittest.TestCase):
    def test_help_comes_first(self):
        from sakura.chat import RULES

        self.assertIn("the first line says to call for help", RULES)


class NetTests(Here):
    """The server is a stand-in that breaks off."""

    def setUp(self):
        super().setUp()
        self.data, self.asked, self.most = pack(), [], 400
        self.sum = hashlib.sha256(self.data).hexdigest()
        patch = mock.patch.object(books, "open_url", self.open)
        patch.start()
        self.addCleanup(patch.stop)

    def open(self, request, timeout):
        address, start = request.full_url, int((request.get_header("Range") or "bytes=0-")[6:-1])
        self.asked.append((address, start))
        if address.endswith("/"):
            body = b'<a href="wikipedia_en_medicine_nopic_2026-09.zim"> <a href="wikipedia_en_medicine_nopic_2026-10.zim"> <a href="wikipedia_en_medicine_maxi_2026-11.zim">'
        elif address.endswith(".sha256"):
            body = f"{self.sum}  name.zim\n".encode()
        else:
            answer = io.BytesIO(self.data[start : start + self.most])
            return self.dress(answer, 206 if start else 200, len(self.data) - start, address)
        return self.dress(io.BytesIO(body), 200, len(body), address)

    @staticmethod
    def dress(answer, status, length, address):
        answer.status, answer.headers, answer.geturl = status, {"Content-Length": str(length)}, lambda: address
        return answer

    def test_it_goes_on_where_it_broke_off(self):
        self.assertEqual(self.books.add("medicine"), 3)
        self.assertGreater(len([start for _address, start in self.asked if start]), 1)
        self.assertEqual(self.reference.sets()[0]["release"], "2026-10")
        self.assertEqual(self.books.add("medicine"), 0, "the newest is here")
        self.assertEqual([each.name for each in sorted(self.books.folder.iterdir())], ["medicine.db", "medicine.zim"])

    def test_the_quickest_mirror_is_taken(self):
        name = "wikipedia_en_medicine_nopic_2026-10.zim"
        named = "".join(f'<url location="x" priority="1">{each}</url>' for each in (f"https://slow.example/{name}", f"https://quick.example/{name}", f"https://gone.example/{name}", f"http://plain.example/{name}", "https://kiwix.org"))
        inner, asked = self.open, []

        def opens(request, timeout):
            address = request.full_url
            asked.append(address)
            if address.endswith(".meta4"):
                return self.dress(io.BytesIO(named.encode()), 200, len(named), address)
            if "gone" in address:
                raise OSError("no route")
            answer = inner(request, timeout)
            if "slow" in address:
                read = answer.read
                answer.read = lambda size=-1: (time.sleep(0.03), read(size))[1]
            return answer

        with mock.patch.object(books, "open_url", opens):
            self.assertEqual(books._quickest(f"{books.FROM}/wikipedia/{name}"), f"https://quick.example/{name}")
            self.assertFalse([each for each in asked if "plain" in each or each == "https://kiwix.org"])
            self.assertEqual(self.books.add("medicine"), 3)
        self.assertEqual(books._quickest(f"{books.FROM}/wikipedia/{name}"), f"{books.FROM}/wikipedia/{name}", "no list of mirrors")

    def test_it_gives_up_when_nothing_comes_and_keeps_what_came(self):
        self.most = 0
        with mock.patch.object(books.time, "sleep") as slept, self.assertRaisesRegex(BookProblem, "goes on from there"):
            self.books.add("medicine")
        self.assertEqual(slept.call_count, 7)

    def test_a_file_with_another_checksum_is_thrown_away(self):
        self.sum = "0" * 64
        with self.assertRaisesRegex(BookProblem, "as it was published"):
            self.books.add("medicine")
        self.assertEqual(list(self.books.folder.iterdir()), [])

    def test_the_command(self):
        app = SimpleNamespace(reference=self.reference)
        for command, says in (({"reference_command": "add", "sets": ["medicine"]}, "3 articles"), ({"reference_command": "", "json": False, "credits": True}, "CC BY-SA"), ({"reference_command": "remove", "sets": ["medicine"]}, "removed")):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(reference_cli._reference(app, SimpleNamespace(**command)), 0)
            self.assertIn(says, out.getvalue())


@unittest.skipUnless(os.environ.get("SAKURA_ZIM"), "reads a real library with SAKURA_ZIM=FILE")
class RealTests(unittest.TestCase):
    def test_every_part_can_be_read(self):
        with Zim(Path(os.environ["SAKURA_ZIM"])) as book:
            for number in range(book.clusters):
                self.assertTrue(book.cluster(number))


if __name__ == "__main__":
    unittest.main()


FIRST_AID = """<html><body><h1>Choking</h1><div class="hatnote navigation">For other uses, see Choke.</div><table class="infobox"><tr><td>Other names</td><td><table><tr><td>Airway obstruction</td></tr></table></td></tr></table>
<figure><figcaption>Two people on a lawn</figcaption></figure><p>Choking is a blocked airway.</p><h2>Law</h2><p>How to treat choking in the eyes of the law, treat, treat.</p>
<h2>Treatment</h2><p>Doctors treat it with instruments.</p><h2>Basic treatment (first aid)</h2><p>Give five back blows, then five abdominal thrusts.</p></body></html>"""
WOUND = "<html><body><h1>Wound</h1><p>A wound is damage to the skin.</p><h2>Management</h2><p>Wash it with clean water, press on it, and cover it.</p></body></html>"


class HelpTests(Here):
    def setUp(self):
        super().setUp()
        self.fill(pages=(*PAGES, ("Choking", FIRST_AID), ("Wound", WOUND)))

    def test_the_box_comes_after_the_introduction(self):
        parts = books._article(FIRST_AID.encode())
        self.assertEqual([each[0] for each in parts], ["Choking", "At a glance", "Law", "Treatment", "Basic treatment (first aid)"])
        self.assertEqual(parts[0][2].strip(), "Choking is a blocked airway.")
        self.assertIn("Airway obstruction", parts[1][2])
        self.assertEqual(books._box_last('<table class="infobox"><p>never closed'), '<table class="infobox"><p>never closed')

    def test_what_to_do_leads_to_first_aid(self):
        found = self.reference.search("What do I do when someone is choking?")
        self.assertEqual(found[0]["heading"], "Basic treatment (first aid)")
        self.assertNotIn("Law", [each["heading"] for each in found])
        self.assertEqual(knowledge.from_reference("What do I do when someone is choking?", self.reference)[0]["title"], "Choking, Basic treatment (first aid)")

    def test_a_cut_is_a_wound_but_not_every_cut(self):
        self.assertEqual({(each["title"], each["heading"]) for each in self.reference.search("how do I treat a cut")} & {("Wound", "Management")}, {("Wound", "Management")})
        self.assertNotIn("Wound", [each["title"] for each in self.reference.search("how do I cut a film")])

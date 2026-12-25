from pathlib import Path

from library_case import LibraryCase


class PackagesTests(LibraryCase):
    def setUp(self):
        super().setUp()
        (self.home / "notes.txt").write_text("hello")
        self.programs.update({"dpkg-query": self.dpkg_query, "dpkg": self.dpkg})

    def dpkg_query(self, *args):
        assert args[:2] == ("--show", "--showformat=${Status}\t${Version}\t${Architecture}\n")
        name = args[2]
        if name == "bash":
            return "install ok installed\t5.3-2ubuntu1\tamd64\n"
        if name == "removed":
            return "deinstall ok config-files\t1.0\tamd64\n"
        return (1, f"dpkg-query: no packages found matching {name}")

    def dpkg(self, *args):
        assert args[:2] == ("--search", "--")
        path = args[2]
        if Path(path).name == "notes.txt":
            return f"demo-package: {path}\n"
        return (1, f"dpkg-query: no path found matching pattern {path}")

    def test_it_shows_an_installed_package(self):
        self.assertEqual(self.looks("packages.info", name="bash"), {
            "name": "bash", "installed": True, "status": "install ok installed",
            "version": "5.3-2ubuntu1", "architecture": "amd64",
        })

    def test_it_says_when_a_package_is_not_installed(self):
        self.assertEqual(self.looks("packages.info", name="missing"), {"name": "missing", "installed": False})
        output = self.looks("packages.info", name="removed")
        self.assertFalse(output["installed"])
        self.assertEqual(output["version"], "1.0")

    def test_only_valid_package_names_are_accepted(self):
        self.assertIn("name", self.fails("packages.info", name="Bad Name"))

    def test_it_shows_the_package_owning_a_file(self):
        self.assertEqual(self.looks("packages.owner", path="notes.txt"), {
            "path": str(self.home / "notes.txt"), "packages": ["demo-package"],
        })

    def test_a_file_with_no_package_is_a_clear_failure(self):
        (self.home / "loose.txt").write_text("x")
        self.assertEqual(self.fails("packages.owner", path="loose.txt"), f"no installed package owns {self.home / 'loose.txt'}")

    def test_without_the_programs_it_says_what_to_install(self):
        del self.programs["dpkg-query"]
        self.assertEqual(self.fails("packages.info", name="bash"), "dpkg-query is not installed. To add it: sudo apt install dpkg")
        del self.programs["dpkg"]
        self.assertEqual(self.fails("packages.owner", path="notes.txt"), "dpkg is not installed. To add it: sudo apt install dpkg")

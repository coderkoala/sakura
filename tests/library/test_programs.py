from library_case import LibraryCase

PROCESSES = {  # number: name, file, share of the processor, memory
    "10": ("Isolated Web Co", "/snap/firefox/1/firefox", "30.0", "512000"),
    "11": ("firefox", "/snap/firefox/1/firefox", "12.0", "1.5g"),
    "12": ("yt-dlp", "/usr/bin/python3.14", "90.0", "40960"),
    "13": ("MainThread", "/usr/bin/node (deleted)", "5.0", "204800"),
    "14": ("kworker/0:1", "-", "0.0", "0"),
}
TITLE = "    PID USER      PR  NI    VIRT    RES    SHR S  %CPU  %MEM     TIME+ COMMAND\n"


class ProgramsTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer["processes"] = dict(PROCESSES)
        self.programs.update(ps=self.ps, top=self.top)

    def ps(self, _all, column):
        at = {"pid=,comm=": 0, "pid=,exe=": 1}[column]
        return "".join(f"{number:>7} {facts[at]}\n" for number, facts in self.computer["processes"].items())

    def top(self, *args):
        rows = "".join(
            f"{number:>7} user      20   0  999999 {memory}  36484 S {share}   1.1   1:00.91 {name}\n"
            for number, (name, _file, share, memory) in self.computer["processes"].items()
        )
        since_the_start = rows.replace("90.0", " 1.0")
        return f"top - 16:54\n\n{TITLE}{since_the_start}\ntop - 16:55\n\n{TITLE}{rows}"

    def test_the_processes_of_a_program_are_counted_together(self):
        output = self.looks("programs.running", sort="memory")
        self.assertEqual(output["programs"][0], {"name": "firefox", "cpu_percent": 42, "memory_mb": 2036, "processes": 2})

    def test_a_script_keeps_its_name_and_the_second_look_counts(self):
        output = self.looks("programs.running")
        self.assertEqual([(each["name"], each["cpu_percent"]) for each in output["programs"][:3]], [("yt-dlp", 90), ("firefox", 42), ("node", 5)])

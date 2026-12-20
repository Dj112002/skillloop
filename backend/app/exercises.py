"""Curated Python exercises plus validation for AI-generated exercises.

Python exercises are executed only in the learner's browser (Pyodide in a Web
Worker). The server never executes submitted or generated code; it validates
the *shape* of exercise data and keeps reference solutions hidden until the
learner has attempted the exercise.
"""
from __future__ import annotations

import keyword
import re
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

DIFFICULTIES = ("beginner", "intermediate", "advanced")


class TestCase(BaseModel):
    args: list[Any] = Field(max_length=6)
    expected: Any = None
    hidden: bool = False


class Example(BaseModel):
    input: str = Field(max_length=300)
    output: str = Field(max_length=300)


class PythonExercise(BaseModel):
    id: str = Field(default="generated", max_length=60)
    title: str = Field(min_length=3, max_length=100)
    difficulty: str = "intermediate"
    topic: str = Field(default="python", max_length=60)
    task: str = Field(min_length=10, max_length=1500)
    requirements: list[str] = Field(default_factory=list, max_length=8)
    examples: list[Example] = Field(default_factory=list, max_length=4)
    function_name: str
    starter_code: str = Field(min_length=10, max_length=2000)
    tests: list[TestCase] = Field(min_length=2, max_length=10)
    hints: list[str] = Field(default_factory=list, max_length=3)
    rubric: list[str] = Field(default_factory=list, max_length=6)
    solution: str = Field(min_length=10, max_length=4000)
    curated: bool = False

    @field_validator("difficulty")
    @classmethod
    def _difficulty(cls, v: str) -> str:
        v = v.lower().strip()
        return v if v in DIFFICULTIES else "intermediate"

    @field_validator("function_name")
    @classmethod
    def _fn_name(cls, v: str) -> str:
        if not v.isidentifier() or keyword.iskeyword(v) or v.startswith("_"):
            raise ValueError("function_name must be a plain Python identifier")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> "PythonExercise":
        pattern = re.compile(rf"^def\s+{re.escape(self.function_name)}\s*\(", re.M)
        if not pattern.search(self.starter_code):
            raise ValueError("starter_code must define the function")
        if not pattern.search(self.solution):
            raise ValueError("solution must define the function")
        if all(t.hidden for t in self.tests):
            raise ValueError("at least one test must be visible")
        for t in self.tests:
            _check_json_safe(t.args)
            _check_json_safe(t.expected)
        return self


def _check_json_safe(value: Any, depth: int = 0) -> None:
    if depth > 6:
        raise ValueError("test data nested too deeply")
    if value is None or isinstance(value, (bool, int, float, str)):
        if isinstance(value, str) and len(value) > 2000:
            raise ValueError("test string too long")
        return
    if isinstance(value, list):
        if len(value) > 200:
            raise ValueError("test list too long")
        for v in value:
            _check_json_safe(v, depth + 1)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise ValueError("dict keys must be strings")
            _check_json_safe(v, depth + 1)
        return
    raise ValueError("unsupported test value type")


def validate_generated(raw: Any) -> tuple[PythonExercise | None, str | None]:
    try:
        ex = PythonExercise.model_validate(raw)
    except ValidationError as exc:
        return None, "; ".join(e["msg"] for e in exc.errors()[:3])
    ex.curated = False
    return ex, None


def public_exercise(ex: dict, reveal_solution: bool) -> dict:
    """Strip the reference solution unless the learner has attempted the exercise."""
    out = {k: v for k, v in ex.items() if k != "solution"}
    if reveal_solution:
        out["solution"] = ex.get("solution")
    return out


def pick_curated(difficulty: str, exclude: set[str], topic_hint: str = "") -> dict:
    pool = [e for e in CURATED if e["id"] not in exclude] or CURATED
    hint_terms = set(re.findall(r"[a-z]+", topic_hint.lower()))
    def score(e: dict) -> tuple[int, int]:
        topical = len(hint_terms & set(re.findall(r"[a-z]+", (e["topic"] + " " + e["title"]).lower())))
        return (int(e["difficulty"] == difficulty), topical)
    return max(pool, key=score)


CURATED: list[dict] = [
    {
        "id": "py-count-vowels", "title": "Count the vowels", "difficulty": "beginner", "topic": "strings",
        "task": "Write count_vowels(text) that returns how many vowels (a, e, i, o, u) appear in text, "
                "ignoring case.",
        "requirements": ["Treat upper- and lower-case letters the same", "Return an int",
                         "Count only a, e, i, o, u (not y)"],
        "examples": [{"input": 'count_vowels("Hello World")', "output": "3"}],
        "function_name": "count_vowels",
        "starter_code": "def count_vowels(text: str) -> int:\n    # Your code here\n    pass\n",
        "tests": [
            {"args": ["Hello World"], "expected": 3},
            {"args": [""], "expected": 0},
            {"args": ["AEIOU aeiou"], "expected": 10, "hidden": True},
            {"args": ["rhythm"], "expected": 0, "hidden": True},
        ],
        "hints": ["Lower-case the string first.", "Loop over characters and check membership in 'aeiou'."],
        "rubric": ["Correct count for mixed case", "Handles empty string", "Readable and concise"],
        "solution": "def count_vowels(text: str) -> int:\n    return sum(1 for ch in text.lower() if ch in 'aeiou')\n",
    },
    {
        "id": "py-reverse-words", "title": "Reverse the words", "difficulty": "beginner", "topic": "strings",
        "task": "Write reverse_words(sentence) that returns the words of sentence in reverse order, "
                "separated by single spaces.",
        "requirements": ["Collapse repeated whitespace", "Strip leading/trailing spaces"],
        "examples": [{"input": 'reverse_words("practice makes progress")', "output": '"progress makes practice"'}],
        "function_name": "reverse_words",
        "starter_code": "def reverse_words(sentence: str) -> str:\n    # Your code here\n    pass\n",
        "tests": [
            {"args": ["practice makes progress"], "expected": "progress makes practice"},
            {"args": ["  one   two  "], "expected": "two one"},
            {"args": [""], "expected": "", "hidden": True},
            {"args": ["single"], "expected": "single", "hidden": True},
        ],
        "hints": ["str.split() with no arguments handles repeated whitespace.", "Try reversed() or slicing [::-1]."],
        "rubric": ["Correct order", "Whitespace handled", "Uses built-ins sensibly"],
        "solution": "def reverse_words(sentence: str) -> str:\n    return ' '.join(sentence.split()[::-1])\n",
    },
    {
        "id": "py-fizzbuzz-list", "title": "FizzBuzz list", "difficulty": "beginner", "topic": "loops",
        "task": "Write fizzbuzz(n) that returns a list of strings for 1..n: 'Fizz' for multiples of 3, "
                "'Buzz' for multiples of 5, 'FizzBuzz' for both, otherwise the number as a string.",
        "requirements": ["Return a list, do not print", "Handle n = 0 by returning []"],
        "examples": [{"input": "fizzbuzz(5)", "output": "['1', '2', 'Fizz', '4', 'Buzz']"}],
        "function_name": "fizzbuzz",
        "starter_code": "def fizzbuzz(n: int) -> list[str]:\n    # Your code here\n    pass\n",
        "tests": [
            {"args": [5], "expected": ["1", "2", "Fizz", "4", "Buzz"]},
            {"args": [0], "expected": []},
            {"args": [15], "expected": ["1", "2", "Fizz", "4", "Buzz", "Fizz", "7", "8", "Fizz", "Buzz",
                                        "11", "Fizz", "13", "14", "FizzBuzz"], "hidden": True},
        ],
        "hints": ["Check the 'both' case (divisible by 15) first.", "Use range(1, n + 1)."],
        "rubric": ["Correct order of checks", "Returns strings", "Edge case n = 0"],
        "solution": ("def fizzbuzz(n: int) -> list[str]:\n    out = []\n    for i in range(1, n + 1):\n"
                     "        if i % 15 == 0:\n            out.append('FizzBuzz')\n        elif i % 3 == 0:\n"
                     "            out.append('Fizz')\n        elif i % 5 == 0:\n            out.append('Buzz')\n"
                     "        else:\n            out.append(str(i))\n    return out\n"),
    },
    {
        "id": "py-word-frequency", "title": "Top word frequencies", "difficulty": "intermediate",
        "topic": "dictionaries",
        "task": "Write top_words(text, k) that returns the k most common words as [word, count] pairs, "
                "lower-cased, ignoring punctuation. Break ties alphabetically.",
        "requirements": ["Words are runs of letters a-z (after lower-casing)",
                         "Sort by count descending, then word ascending", "Return a list of [word, count] lists"],
        "examples": [{"input": 'top_words("a b a, B c", 2)', "output": "[['a', 2], ['b', 2]]"}],
        "function_name": "top_words",
        "starter_code": "def top_words(text: str, k: int) -> list[list]:\n    # Your code here\n    pass\n",
        "tests": [
            {"args": ["a b a, B c", 2], "expected": [["a", 2], ["b", 2]]},
            {"args": ["Hello hello world!", 1], "expected": [["hello", 2]]},
            {"args": ["", 3], "expected": [], "hidden": True},
            {"args": ["z y x y z z", 5], "expected": [["z", 3], ["y", 2], ["x", 1]], "hidden": True},
        ],
        "hints": ["re.findall(r'[a-z]+', text.lower()) extracts words.",
                  "collections.Counter counts; sort with key=lambda p: (-p[1], p[0])."],
        "rubric": ["Correct tokenisation", "Correct tie-breaking", "Returns lists, not tuples"],
        "solution": ("import re\nfrom collections import Counter\n\n"
                     "def top_words(text: str, k: int) -> list[list]:\n"
                     "    counts = Counter(re.findall(r'[a-z]+', text.lower()))\n"
                     "    ranked = sorted(counts.items(), key=lambda p: (-p[1], p[0]))\n"
                     "    return [[w, c] for w, c in ranked[:k]]\n"),
    },
    {
        "id": "py-two-sum", "title": "Two sum indices", "difficulty": "intermediate", "topic": "hash maps",
        "task": "Write two_sum(nums, target) that returns the indices [i, j] (i < j) of the two numbers that add "
                "up to target, or [] if none exist. Aim for a single pass.",
        "requirements": ["Return the first pair found scanning left to right by j", "O(n) time is the goal"],
        "examples": [{"input": "two_sum([2, 7, 11, 15], 9)", "output": "[0, 1]"}],
        "function_name": "two_sum",
        "starter_code": "def two_sum(nums: list[int], target: int) -> list[int]:\n    # Your code here\n    pass\n",
        "tests": [
            {"args": [[2, 7, 11, 15], 9], "expected": [0, 1]},
            {"args": [[3, 2, 4], 6], "expected": [1, 2]},
            {"args": [[1, 2, 3], 100], "expected": [], "hidden": True},
            {"args": [[3, 3], 6], "expected": [0, 1], "hidden": True},
        ],
        "hints": ["Store each number's index in a dict as you go.",
                  "For each value, check whether target - value is already in the dict."],
        "rubric": ["Correct indices", "Handles no-solution case", "Single pass with a dict"],
        "solution": ("def two_sum(nums: list[int], target: int) -> list[int]:\n    seen = {}\n"
                     "    for j, v in enumerate(nums):\n        if target - v in seen:\n"
                     "            return [seen[target - v], j]\n        seen.setdefault(v, j)\n    return []\n"),
    },
    {
        "id": "py-running-average", "title": "Running average", "difficulty": "intermediate", "topic": "lists",
        "task": "Write running_average(values) that returns a list where item i is the average of values[0..i], "
                "rounded to 2 decimal places.",
        "requirements": ["Return [] for an empty list", "Round each result with round(x, 2)"],
        "examples": [{"input": "running_average([2, 4, 6])", "output": "[2.0, 3.0, 4.0]"}],
        "function_name": "running_average",
        "starter_code": "def running_average(values: list[float]) -> list[float]:\n    # Your code here\n    pass\n",
        "tests": [
            {"args": [[2, 4, 6]], "expected": [2.0, 3.0, 4.0]},
            {"args": [[]], "expected": []},
            {"args": [[1, 2]], "expected": [1.0, 1.5], "hidden": True},
            {"args": [[10, 0, 5]], "expected": [10.0, 5.0, 5.0], "hidden": True},
        ],
        "hints": ["Keep a running total as you loop.", "Divide by the number of items seen so far (i + 1)."],
        "rubric": ["Correct averages", "Rounding applied", "Linear time"],
        "solution": ("def running_average(values: list[float]) -> list[float]:\n    out, total = [], 0\n"
                     "    for i, v in enumerate(values):\n        total += v\n"
                     "        out.append(round(total / (i + 1), 2))\n    return out\n"),
    },
    {
        "id": "py-flatten", "title": "Flatten nested lists", "difficulty": "advanced", "topic": "recursion",
        "task": "Write flatten(items) that takes a list which may contain nested lists to any depth and returns "
                "a flat list of the non-list values in order.",
        "requirements": ["Preserve left-to-right order", "Work for arbitrary nesting depth"],
        "examples": [{"input": "flatten([1, [2, [3, 4]], 5])", "output": "[1, 2, 3, 4, 5]"}],
        "function_name": "flatten",
        "starter_code": "def flatten(items: list) -> list:\n    # Your code here\n    pass\n",
        "tests": [
            {"args": [[1, [2, [3, 4]], 5]], "expected": [1, 2, 3, 4, 5]},
            {"args": [[]], "expected": []},
            {"args": [[[[["deep"]]], "x"]], "expected": ["deep", "x"], "hidden": True},
            {"args": [[[], [1, []], 2]], "expected": [1, 2], "hidden": True},
        ],
        "hints": ["If an element is a list, flatten it and extend the result.",
                  "isinstance(x, list) tells you whether to recurse."],
        "rubric": ["Handles arbitrary depth", "Preserves order", "Clear base case"],
        "solution": ("def flatten(items: list) -> list:\n    out = []\n    for x in items:\n"
                     "        if isinstance(x, list):\n            out.extend(flatten(x))\n        else:\n"
                     "            out.append(x)\n    return out\n"),
    },
    {
        "id": "py-balanced-brackets", "title": "Balanced brackets", "difficulty": "advanced", "topic": "stacks",
        "task": "Write is_balanced(s) that returns True if every bracket in s — (), [], {} — is closed in the "
                "correct order. Ignore all other characters.",
        "requirements": ["Return a bool", "Other characters do not affect the result"],
        "examples": [{"input": 'is_balanced("f(a[1]) {ok}")', "output": "True"},
                     {"input": 'is_balanced("(]")', "output": "False"}],
        "function_name": "is_balanced",
        "starter_code": "def is_balanced(s: str) -> bool:\n    # Your code here\n    pass\n",
        "tests": [
            {"args": ["f(a[1]) {ok}"], "expected": True},
            {"args": ["(]"], "expected": False},
            {"args": [""], "expected": True, "hidden": True},
            {"args": ["(("], "expected": False, "hidden": True},
            {"args": ["{[()()]}"], "expected": True, "hidden": True},
        ],
        "hints": ["Push opening brackets onto a stack.",
                  "On a closing bracket, the stack top must be its matching opener."],
        "rubric": ["Correct for nesting and order", "Handles leftovers on the stack", "Uses a stack"],
        "solution": ("def is_balanced(s: str) -> bool:\n    pairs = {')': '(', ']': '[', '}': '{'}\n    stack = []\n"
                     "    for ch in s:\n        if ch in '([{':\n            stack.append(ch)\n"
                     "        elif ch in pairs:\n            if not stack or stack.pop() != pairs[ch]:\n"
                     "                return False\n    return not stack\n"),
    },
]
for _e in CURATED:
    _e["curated"] = True

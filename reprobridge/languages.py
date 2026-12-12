"""File recognition and conservative command suggestions, never tool installation."""

from pathlib import PurePosixPath

GROUPS = {
    "Python": "py pyw pyi",
    "JavaScript": "js cjs mjs jsx",
    "TypeScript": "ts tsx mts cts",
    "Pawn": "pwn pawn sma",
    "C": "c",
    "C++": "cc cpp cxx hpp hxx hh ipp",
    "Objective-C": "mm",
    "C#": "cs csx",
    "F#": "fs fsx fsi",
    "Visual Basic": "vb",
    "Java": "java",
    "Kotlin": "kt kts",
    "Scala": "scala sc",
    "Groovy": "groovy",
    "Go": "go",
    "Rust": "rs",
    "Zig": "zig",
    "D": "d",
    "Nim": "nim",
    "Swift": "swift",
    "Ruby": "rb rake",
    "PHP": "php phtml",
    "Perl": "pl pm",
    "Raku": "raku rakumod",
    "Lua": "lua",
    "Luau": "luau",
    "Julia": "jl",
    "R": "r",
    "Dart": "dart",
    "GDScript": "gd",
    "Shell": "sh bash zsh ksh",
    "Fish": "fish",
    "PowerShell": "ps1 psm1",
    "Batch": "bat cmd",
    "Haskell": "hs lhs",
    "OCaml": "ml mli",
    "Elixir": "ex exs",
    "Erlang": "erl hrl",
    "Clojure": "clj cljs cljc",
    "Common Lisp": "lisp lsp",
    "Scheme": "scm",
    "Racket": "rkt",
    "Ada": "adb ads",
    "Pascal": "pas pp",
    "Fortran": "f for f90 f95 f03 f08",
    "COBOL": "cob cbl",
    "Assembly": "asm s",
    "Solidity": "sol",
    "SQL": "sql",
    "Vue": "vue",
    "Svelte": "svelte",
    "HTML": "html htm",
    "CSS": "css scss less",
    "Tcl": "tcl",
    "Crystal": "cr",
    "V": "vsh",
    "Haxe": "hx",
    "Elm": "elm",
    "Prolog": "prolog",
    "Verilog": "sv svh",
    "VHDL": "vhd vhdl",
    "WAT": "wat",
}
SUFFIXES = {"." + ext: lang for lang, exts in GROUPS.items() for ext in exts.split()}
SOURCE_SUFFIXES = set(SUFFIXES) | {".h", ".inc", ".m", ".v"}

# Explicit argv. Never infer flags or commands from source comments.
TOOLS = {
    ".pwn": "pawncc",
    ".pawn": "pawncc",
    ".sma": "pawncc",
    ".c": "gcc -fsyntax-only",
    ".cpp": "g++ -fsyntax-only",
    ".cc": "g++ -fsyntax-only",
    ".cxx": "g++ -fsyntax-only",
    ".java": "javac",
    ".go": "go tool compile",
    ".rs": "rustc --emit=metadata",
    ".zig": "zig build-obj",
    ".rb": "ruby",
    ".php": "php",
    ".pl": "perl",
    ".lua": "lua",
    ".sh": "sh",
    ".bash": "bash",
    ".swift": "swift",
    ".dart": "dart",
    ".r": "Rscript",
    ".jl": "julia",
    ".exs": "elixir",
    ".hs": "runghc",
    ".tcl": "tclsh",
    ".pas": "fpc",
    ".kt": "kotlinc",
    ".scala": "scalac",
    ".nim": "nim check",
    ".cs": "csc",
    ".py": "python",
    ".js": "node",
    ".mjs": "node",
    ".cjs": "node",
    ".ts": "tsc --noEmit",
}


def languages(files):
    seen = {SUFFIXES.get(PurePosixPath(p).suffix.lower()) for p in files}
    return [name for name in GROUPS if name in seen]


def suggestions(files):
    choices = []
    for p in sorted(files):
        path = PurePosixPath(p)
        flags = TOOLS.get(path.suffix.lower())
        if flags and not p.startswith(("-", "@")):
            rank = (
                path.stem.lower() not in {"main", "app", "index"},
                len(path.parts),
                p,
            )
            choices.append((rank, [*flags.split(), p]))
    return [cmd for _, cmd in sorted(choices)]

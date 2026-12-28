"""The colours of the desktop. This is the example of a capability that changes something."""

from sakura import kit

SCHEMES = {"dark": "BreezeDark", "light": "BreezeLight"}
NEEDS = {"plasma-apply-colorscheme": "plasma-workspace"}


def in_use(ctx) -> str:
    for row in kit.run(ctx, "plasma-apply-colorscheme", "--list-schemes").splitlines():
        if "(current color scheme)" in row:  # * BreezeDark (current color scheme)
            return row.split()[1]
    raise kit.Fail("Plasma does not say which colours it uses")


@kit.capability(
    "theme.set",
    "Switch the desktop to dark or light colours",
    says=[
        ("change to the dark colours", {"style": "dark"}),
        ("change to the light colours", {"style": "light"}),
        ("give the desktop dark colours", {"style": "dark"}),
    ],
    args={"style": kit.choice("which colours", *SCHEMES)},
    risk="modify",  # a model has to ask before it runs this
    undo="Run it again with the other style. The approval card says which colours were in use",
    needs=NEEDS,
)
def set_theme(ctx, style):
    kit.run(ctx, "plasma-apply-colorscheme", SCHEMES[style])
    return {"colours": in_use(ctx)}


@set_theme.preview
def _(ctx, style):
    # One sentence for the approval card: what will happen, and how it is now. It may look, but never change anything.
    return f"switch the desktop to {style} colours. It uses {in_use(ctx)} now"


@set_theme.check
def _(ctx, output, style):
    # Never trust `output` or the exit code here. Some changes take a moment, so give it one.
    done = kit.wait(ctx, lambda: in_use(ctx) == SCHEMES[style])
    return done, f"the desktop uses {in_use(ctx)}"

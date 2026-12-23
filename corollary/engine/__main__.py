"""Entry point for `python -m corollary.engine`: a Phase 1 stub that raises.

The engine does not run from here. Its runtime, scheduler and sockets start
in the API's lifespan (`corollary.api:app`, or the unattended launchers'
`corollary.api:headless_app`); see CLAUDE.md *Commands*. The scanner and the
risk manager are still unbuilt: see PRD.md §11 for the build order.
"""


def main() -> None:
    raise NotImplementedError(
        "corollary.engine has no standalone entry point: the engine runs in the"
        " API's lifespan (uvicorn corollary.api:app). See CLAUDE.md Commands."
    )


if __name__ == "__main__":
    main()

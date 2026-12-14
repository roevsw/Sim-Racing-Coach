# Contributing

Thank you for wanting to help. Bug reports, ideas and pull requests are all welcome.

## Reporting a bug

Open an issue with what you did, what you expected and what happened instead. These three things are
what an answer needs (the user manual, chapter 17, says where to find them):

- the console window's text;
- the exact line the page or the second screen shows;
- the name of the drive's folder, for example `2026-12-11_2214_ams2_monza_formula-hitech-gen1-model3`.

## Ideas and questions

Open an issue. For a larger change, please open an issue before writing the code, so we can agree on the
approach first.

## Pull requests

- Keep one pull request to one change, and say in its description what it changes and why.
- Run the tests before you open it; no game is needed:

  ```
  .venv\Scripts\python.exe -m pytest -n 6 --dist loadfile -m "not load"
  ```

- Add or update tests for what you change, and the user manual (`docs/manual/`) when what the user sees
  changes.
- The recording comes first: a change must never make the recorder lose or alter a frame.
- Every commit carries the name of the person who wrote it.

By opening a pull request you agree that your contribution is published under the MIT License in
`LICENSE`, like the rest of the code.

## Security problems

Do not open a public issue: follow `SECURITY.md`.

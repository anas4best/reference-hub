# Contributing to Reference Hub

Contributions are welcome. You can help by reporting bugs, suggesting improvements, updating documentation, or submitting code.

## Report a bug or suggest an idea

Open a GitHub issue with a clear title. For bugs, include your operating system, what you expected, what happened, and steps to reproduce it. Use a sample PDF you have permission to share if the issue depends on a document. Leave personal library data out of reports.

## Submit a pull request

1. Fork the repository and create a branch for your change.
2. Set up the project using the [installation instructions](README.md#run-from-source).
3. Make a focused change and add or update tests where appropriate.
4. Run the tests, then push your branch to your fork and open a pull request describing the change and how you tested it.

For larger changes, consider discussing the idea in an issue first.

## Run the tests

With the project virtual environment active, run

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
```

On Windows, if you have not activated the environment, use `./.venv/Scripts/python.exe` in place of `python`.

For changes to the reader or library, check the affected workflow with a sample PDF and a separate test library. Keep original PDFs and existing user data intact.

## License

By contributing, you agree that your contribution can be distributed under the project's [GPL-3.0-only license](LICENSE). Only submit material you have permission to contribute.

# Cancellation at the submission checkpoint

These are screenshots of the real OpenDirector canvas with an isolated generation fixture. They were captured after reopening Generation History in English. The frontend is identical in both runs.

| Version | Saved job | Calls to the model fixture |
| --- | --- | --- |
| Main `de48ba1435d21b6d70896cf512fa8ca73f713a17` | Failed | 0 |
| Candidate `343e56e55b6ba9486a553adb55fbe6820137ff79` | Cancelled | 0 |

1. Create an image node and submit one job.
2. Intercept the worker's submission checkpoint. A separate runtime records cancellation and writes the terminal status before the first worker finishes that checkpoint.
3. Let the first worker finish. Open **Generation history** and inspect the original job.

The [before screenshot](base.png) shows the cancellation overwritten by a failure. The [after screenshot](candidate.png) shows the saved cancellation. A separate regression catches the earlier intermediate patch making an extra provider call. The current candidate preserves the state and sends no request.

The fixture uses the interleaving in `tests/test_creation_generation_service.py::test_cancel_from_another_worker_stops_before_provider_submission`. The other recovery regression verifies that explicit recovery can query the original accepted task without another generation submission.

# SPDX-License-Identifier: Apache-2.0
"""What is left of the release train (ADR 0302, S58-30c): its workflow `ReleaseTrain` (`workflow.py`) and the
activities it calls (`activities.py`), so that a train that had left when the platform was upgraded finishes
its departure, and so that the recorded histories still replay. **Nothing starts one or boards one any
more**, and the worker ends the ones that run when it starts (`retire.py`).

Nothing here is imported when the extension loads: only the worker's calls import it."""

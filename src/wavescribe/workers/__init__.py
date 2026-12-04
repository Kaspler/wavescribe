# SPDX-License-Identifier: Apache-2.0
"""The pipeline's workers, each beside the core that builds them (pipeline.py).

- drops.py: the work dropped, counted: since the start, per station over ten minutes, and in
  the log once a minute.
- queue.py: the work queue the speech and translation threads take their jobs from, the
  translation thread's jobs and the order of the LLM's work.
"""

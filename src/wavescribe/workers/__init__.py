# SPDX-License-Identifier: Apache-2.0
"""The pipeline's workers, each beside the core that builds them (pipeline.py).

- queue.py: the work queue the speech and translation threads take their jobs from, the
  translation thread's jobs and the order of the LLM's work.
"""

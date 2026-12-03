# SPDX-License-Identifier: Apache-2.0
"""What is behind ``wavescribe.store.Store``, in parts. Outside the store only what is on disk
(``schema.SCHEMA_VERSION``) and the errors opening it raises (``database.NewerData``,
``database.NotCopied``, ``database.StoreDamaged``) are imported, never a part."""

# SPDX-License-Identifier: Apache-2.0
"""The radio command for the tests: receiver A as it lists it."""

from wavescribe.radio import cli as radio_cli

RX = radio_cli.Receiver("00001234", 30.0, 0, "receiver A")

# SPDX-License-Identifier: Apache-2.0
"""A receiver's name as people write it, made once from its USB maker and product strings
(sources/sdr.display_name), for the page, the CLI, doctor and the API alike."""

from __future__ import annotations

import pytest

from wavescribe.doctor import parse_usb_dongles
from wavescribe.sources.sdr import display_name, parse_dongles


@pytest.mark.parametrize(
    ("vendor", "product", "name"),
    [
        ("RTLSDRBlog", "Blog V4", "RTL-SDR Blog V4"),  # the usual form, "Blog" said once
        ("RTLSDRBlog", "Blog V3", "RTL-SDR Blog V3"),
        ("Realtek", "RTL2838UHIDIR", "Realtek RTL2832U"),  # the chip, not its descriptor
        ("Acme", "Acme Stick 2", "Acme Stick 2"),  # the maker named again in the product
        ("Acme Radio", "Radio  Stick", "Acme Radio Stick"),  # a word repeated between them
        ("  Acme ", " Stick   2 ", "Acme Stick 2"),  # unknown: as they are, spaces tidied
        ("", "Generic RTL2832U", "Generic RTL2832U"),
        ("Acme", "", "Acme"),
    ],
)
def test_a_receivers_name_reads_like_its_name(vendor: str, product: str, name: str) -> None:
    assert display_name(vendor, product) == name


def test_the_listing_and_the_usb_registry_both_give_it() -> None:
    (d,) = parse_dongles("Found 1 device(s):\n  0:  RTLSDRBlog, Blog V4, SN: 00001234\n")
    assert (d["vendor"], d["product"], d["name"]) == ("RTLSDRBlog", "Blog V4", "RTL-SDR Blog V4")
    ioreg = (
        "+-o Blog V4@00110000  <class IOUSBHostDevice, id 0x100002, registered, matched, active>\n"
        '    "idProduct" = 10296\n    "idVendor" = 3034\n    "USB Product Name" = "Blog V4"\n'
        '    "USB Vendor Name" = "RTLSDRBlog"\n    "USB Serial Number" = "00001234"\n'
    )
    (u,) = parse_usb_dongles(ioreg)
    assert u["name"] == "RTL-SDR Blog V4" and u["product"] == "Blog V4"

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from geno.models import RentalUnit

if TYPE_CHECKING:
    from report.nk.generator import NkReportGenerator
    from report.nk.rental_unit import NkRentalUnit


@dataclass
class NkSection:
    id: str
    name: str
    area: float = 0
    _rental_units: list["NkRentalUnit"] = field(default_factory=list)

    def to_json(self):
        return {"id": self.id, "name": self.name, "area": self.area}

    @classmethod
    def from_json(cls, data):
        area = 0  # The area will be calculated later based on the rental units assigned to this section
        return cls(id=data["id"], name=data["name"], area=area)

    def assign_rental_unit(self, rental_unit: "NkRentalUnit"):
        if rental_unit not in self._rental_units:
            self._rental_units.append(rental_unit)
            if rental_unit.area:
                self.area += rental_unit.area


NK_DEFAULT_SECTIONS = [
    NkSection(id="allgemein", name="Allgemein"),
    NkSection(id="wohnen", name="Wohnen"),
    NkSection(id="gewerbe", name="Gewerbe"),
    NkSection(id="lager", name="Lager/Sonstiges"),
]


def map_rental_unit_to_section(ru: RentalUnit, nkg: "NkReportGenerator"):
    section = None
    # Default is mapping by rental type
    if ru.rental_type in ("Wohnung", "Grosswohnung", "Zimmer", "Selbstausbau"):
        section = nkg.get_section_by_id("wohnen")
    elif ru.rental_type in ("Gewerbe", "Hobby"):
        section = nkg.get_section_by_id("gewerbe")
    elif ru.rental_type in ("Lager",):
        section = nkg.get_section_by_id("lager")

    # Handle special cases by label, TODO: Get this from configuration
    if ru.label in ("Dachküche",):
        section = nkg.get_section_by_id("wohnen")
    elif ru.label in (
        "Teeküche",
        "Lückenraum Holliger rechts",
        "Lückenraum Holliger links",
        "Quartierraum Holliger",
    ):
        section = nkg.get_section_by_id("gewerbe")
    elif ru.label in ("Lagerraum", "Lagerabteil"):
        section = nkg.get_section_by_id("lager")

    return section

import datetime
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from geno.models import Building, RentalUnit

if TYPE_CHECKING:
    from report.nk.contract import NkContract
    from report.nk.generator import NkReportGenerator
from report.nk.section import NkSection, map_rental_unit_to_section


class NkVirtualRentalUnitId:
    COMMON: int = -1  # Common costs (e.g., Allgemeinstrom)
    NK_FLAT: int = -2  # "Pauschale NK"
    ELECTRICITY_FLAT: int = -3  # "Pauschale Strom"


@dataclass
class NkRentalUnit:
    id: int
    name: str
    label: str | None = None
    section: NkSection | None = None
    building: Building | None = None
    area: float = 0.0
    volume: float = 0.0
    min_occupancy: float = 0
    rooms: float = 0
    custom_weights: dict[str, float] = field(default_factory=dict)
    akonto: float = 0.0
    nk_pauschal: float = 0.0
    strom_pauschal: float = 0.0
    rent_net: float = 0.0
    contract_ids: "list[NkContract] | None" = None
    is_allgemein: bool = False
    is_virtual: bool = False
    assigned_contract_per_month: "dict[int, NkContract] | None" = None
    virtual_contract_id: int | None = None

    @classmethod
    def from_rental_unit(cls, unit: RentalUnit, nkg: "NkReportGenerator"):
        label = cls.get_label(unit)
        section = map_rental_unit_to_section(unit, nkg)
        if not section:
            raise ValueError("Keine Bereichs-Zuordnung")
        is_allgemein = cls.is_rental_unit_allgemein(unit)
        if is_allgemein:
            area = 0.0
            volume = 0.0
            min_occupancy = 0
            rooms = 0
        else:
            try:
                area = float(unit.area)
                if unit.volume:
                    volume = float(unit.volume)
                else:
                    nkg.log.append(f"WARNING: Unit {label} has no volume.")
                    nkg.add_warning("Kein Volumen definiert", label)
                    volume = 0
                min_occupancy = float(unit.min_occupancy) if unit.min_occupancy else 0
                rooms = float(unit.rooms) if unit.rooms else 0
            except TypeError as e:
                nkg.log.append(unit)
                raise TypeError(
                    "ERROR: %s for %s (area=%s, volume=%s, min_occupancy=%s, rooms=%s)"
                    % (e, unit.name, unit.area, unit.volume, unit.min_occupancy, unit.rooms)
                ) from None
        obj = cls(
            id=unit.id,
            name=unit.name,
            label=label,
            section=section,
            building=unit.building,
            area=area,
            volume=volume,
            min_occupancy=min_occupancy,
            rooms=rooms,
            is_allgemein=cls.is_rental_unit_allgemein(unit),
            akonto=nkg.num_months * float(unit.nk) if unit.nk else 0,
            nk_pauschal=nkg.num_months * float(unit.nk_flat) if unit.nk_flat else 0,
            strom_pauschal=(
                nkg.num_months * float(unit.nk_electricity) if unit.nk_electricity else 0
            ),
            rent_net=float(unit.rent_netto),
            virtual_contract_id=-1 * unit.virtual_contract.id if unit.virtual_contract else None,
        )
        obj.contract_ids = []
        obj.load_custom_weights(unit)
        return obj

    @classmethod
    def is_rental_unit_allgemein(cls, ru: RentalUnit):
        return ru.rental_type in ("Parkplatz", "Gemeinschaftsräume/Diverses")

    @classmethod
    def get_label(cls, ru: RentalUnit):
        if ru.label:
            return f"{ru.label} {ru.name}"
        else:
            return f"{ru.rental_type} {ru.name}"

    def add_contract_id(self, contract_id):
        if self.contract_ids is None:
            self.contract_ids = []
        if contract_id not in self.contract_ids:
            self.contract_ids.append(contract_id)

    def get_contract_ids(self):
        return self.contract_ids or []

    def assign_month_to_contract(
        self, month_index: int, contract: "NkContract", date: dict[str, datetime.date]
    ):
        if self.assigned_contract_per_month is None:
            self.assigned_contract_per_month = {}
        self.assigned_contract_per_month[month_index] = contract
        contract.assign_rental_unit_month(self, date)

    def get_assigned_contract_for_month(self, month_index: int):
        if self.assigned_contract_per_month is None:
            return None
        return self.assigned_contract_per_month.get(month_index, None)

    def load_custom_weights(self, ru: RentalUnit):
        for weight in ru.rentalunitweight_set.all():
            self.custom_weights[f"ru_weight_type_{weight.name.id}"] = float(weight.weight)

    def get_weight(self, key):
        if key.startswith("ru_weight_type_"):
            return self.custom_weights.get(key, 0.0)
        return getattr(self, key, 0.0)

    def get_context(self):
        return {
            "id": self.id,
            "rental_nr": self.name,
            "rental_unit": self.label,
            "section": self.section,
            "area": self.area,
            "volume": self.volume,
            "building": self.building.full_name,
            # "min_occupancy": self.min_occupancy,
            # "rooms": self.rooms,
        }

    def to_json(self):
        return {
            "id": self.id,
            "name": self.name,
            "label": self.label,
            "section": self.section.to_json() if self.section else None,
            "building": (
                {"id": self.building.id, "name": self.building.name} if self.building else None
            ),
            "area": self.area,
            "volume": self.volume,
            "min_occupancy": self.min_occupancy,
            "custom_weights": self.custom_weights,
            "rooms": self.rooms,
            "akonto": self.akonto,
            "nk_pauschal": self.nk_pauschal,
            "strom_pauschal": self.strom_pauschal,
            "rent_net": self.rent_net,
            "contract_ids": self.contract_ids,
            "is_allgemein": self.is_allgemein,
            "is_virtual": self.is_virtual,
            "assigned_contract_per_month": {
                str(k): v.id for k, v in (self.assigned_contract_per_month or {}).items()
            },
            "virtual_contract_id": self.virtual_contract_id,
        }

    @classmethod
    def from_json(cls, data, sections=None):
        sections = sections or []
        section = None
        if data.get("section"):
            section_id = data["section"].get("id")
            for s in sections:
                if s.id == section_id:
                    section = s
                    break

        building_id = data.get("building", {}).get("id")
        building = Building.objects.filter(id=building_id).first() if building_id else None

        obj = cls(
            id=int(data["id"]),
            name=data["name"],
            label=data.get("label"),
            section=section,
            building=building,
            area=data.get("area", 0.0),
            volume=data.get("volume", 0.0),
            min_occupancy=data.get("min_occupancy", 0),
            rooms=data.get("rooms", 0),
            custom_weights=data.get("custom_weights", {}),
            akonto=data.get("akonto", 0.0),
            nk_pauschal=data.get("nk_pauschal", 0.0),
            strom_pauschal=data.get("strom_pauschal", 0.0),
            rent_net=data.get("rent_net", 0.0),
            is_allgemein=data.get("is_allgemein", False),
            is_virtual=data.get("is_virtual", False),
            virtual_contract_id=data.get("virtual_contract_id"),
        )
        obj.contract_ids = data.get("contract_ids")
        obj.assigned_contract_per_month = {
            int(k): v for k, v in data.get("assigned_contract_per_month", {}).items()
        }
        if obj.section:
            obj.section.assign_rental_unit(obj)
        return obj

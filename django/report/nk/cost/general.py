from typing import TYPE_CHECKING

from geno.utils import nformat

from ..measurement_data import NkMeasurementDataContractFactors
from ..section import NkSection
from .base import NkCost, NkCostValueType

if TYPE_CHECKING:
    from report.nk.generator import NkContract, NkRentalUnit, NkReportGenerator


class NkTotalCost(NkCost):
    """Total costs (one number) that are distributed with a simple key."""

    cost_type_id = "simple_total"

    def __init__(self, report_generator: "NkReportGenerator", cost_config: dict):
        super().__init__(report_generator, cost_config)
        self.rental_unit_usage = cost_config.get("object_weights", "area")
        ## TODO: Get name and unit also from config?
        if self.rental_unit_usage == "area":
            self.add_value_type(NkCostValueType.USAGE, "Fläche", "m2")
        elif self.rental_unit_usage == "volume":
            self.add_value_type(NkCostValueType.USAGE, "Volumen", "m3")
        else:
            self.add_value_type(NkCostValueType.USAGE, "Faktor", "")
        self._total_amount = cost_config.get("Betrag", 0)

    def load_input_data(self):
        super().load_input_data()
        self.load_building_totals()
        self.load_rental_unit_usage()
        self.normalize_monthly_amounts()

    def load_building_totals(self):
        self.total_values[NkCostValueType.COST].amount = self.get_total_costs()

    def get_total_costs(self):
        return self._total_amount

    def load_rental_unit_usage(self):
        # We use the weights as usage
        self._calculate_weights()
        for ru in self.generator.rental_units:
            weight = self.rental_unit_values[ru.id][NkCostValueType.WEIGHT].amount
            self.rental_unit_values[ru.id][NkCostValueType.USAGE].amount = weight
            self.section_values[ru.section.id][NkCostValueType.USAGE].amount += weight
            self.total_values[NkCostValueType.USAGE].amount += weight

    def get_rental_unit_weights(self, ru):
        """Use the usage as weight."""
        if self.rental_unit_usage == "uniform":
            ## The base class returns uniform weights
            return super().get_rental_unit_weights(ru)
        return [
            ru.get_weight(self.rental_unit_usage) / self.generator.num_months
        ] * self.generator.num_months

    def to_json(self):
        data = super().to_json()
        data["rental_unit_usage"] = self.rental_unit_usage
        data["total_amount"] = self._total_amount
        return data

    def _from_json(self, data):
        self.rental_unit_usage = data.get("rental_unit_usage", "area")
        self._total_amount = data.get("total_amount", 0)

    def get_assigned_usage(
        self, contract: "NkContract", rental_unit: "NkRentalUnit | None" = None
    ):
        return self._get_assigned_amount(NkCostValueType.USAGE, contract, rental_unit)

    def get_section_usage(self, section: NkSection):
        return self._get_section_amount(section, NkCostValueType.USAGE)

    def get_building_usage(self):
        return self._get_building_amount(NkCostValueType.USAGE)

    def _get_context(self, ru: "NkRentalUnit", contract: "NkContract") -> dict:
        ctx = super()._get_context(ru, contract)
        amount = self.get_assigned_cost(contract, ru)
        usage = self.get_assigned_usage(contract, ru)
        building_amount = self.get_building_cost()
        building_usage = self.get_building_usage()
        ctx.update(
            {
                "name": self.name,
                "chf": nformat(amount),
                "chft": nformat(building_amount),
                "use": nformat(usage),
                "uset": nformat(building_usage),
                "eh": nformat(building_amount / building_usage),
                "include_in_details": True,
            }
        )
        return ctx

    def update_context(
        self, ru: "NkRentalUnit", contract: "NkContract", context: dict, aggregated_values: dict
    ) -> None:
        context["section_details"] = True


class NkMonthlyCost(NkCost):
    """Monthly costs that are distributed with a simple key."""

    cost_type_id = "simple_monthly"


class NkTotalEnergyCost(NkCost):
    """Energy costs that are distributed with a simple key."""

    cost_type_id = "energy"

    def __init__(self, report_generator: "NkReportGenerator", cost_config: dict):
        super().__init__(report_generator, cost_config)
        self.base_cost_factor = 0.3  # default 30/70% split
        self.base_cost_object_weights = None
        self.usage_cost_object_weights = None
        self.add_value_type(NkCostValueType.USAGE, "Verbrauch", "kWh")

    def to_json(self):
        data = super().to_json()
        data["base_cost_factor"] = self.base_cost_factor
        data["base_cost_object_weights"] = self.base_cost_object_weights
        data["usage_cost_object_weights"] = self.usage_cost_object_weights
        return data

    def _from_json(self, data):
        self.base_cost_factor = data.get("base_cost_factor", 0.3)
        self.base_cost_object_weights = data.get("base_cost_object_weights")
        self.usage_cost_object_weights = data.get("usage_cost_object_weights")


class NkPerRentalUnitCost(NkCost):
    """Costs calculated individually per rental unit based on per-unit and per-person fees.

    - If the rental unit has a fixed fee (looked up by name), use that.
    - Otherwise, if the unit has a min_occupancy, the cost is:
        fee_per_unit + min_occupancy * fee_per_person
    - Monthly amounts are scaled by the monthly weights.

    Config is passed via cost_config:
      fee_per_unit   – the per-unit fee (CHF/month)
      fee_per_person – the per-person fee (CHF/month × min_occupancy)
      fixed_fees     – a dict {rental_unit_name: CHF/month}
    """

    cost_type_id = "per_rental_unit"

    def __init__(self, report_generator: "NkReportGenerator", cost_config: dict):
        super().__init__(report_generator, cost_config)
        self.fee_per_unit = cost_config.get("fee_per_unit")
        self.fee_per_person = cost_config.get("fee_per_person")
        self.fixed_fees = cost_config.get("fixed_fees")

    def load_input_data(self):
        super().load_input_data()
        fee_per_unit = self.fee_per_unit or 0
        fee_per_person = self.fee_per_person or 0
        fixed_fees = self.fixed_fees or {}

        monthly_weights = self.get_monthly_weights()

        for ru in self.generator.rental_units:
            if ru.is_virtual:
                chf_per_month = 0
            elif ru.name in fixed_fees:
                chf_per_month = fixed_fees[ru.name]
            elif ru.min_occupancy:
                chf_per_month = fee_per_unit + ru.min_occupancy * fee_per_person
            else:
                chf_per_month = 0

            monthly_amounts = [mw * chf_per_month for mw in monthly_weights]
            self.rental_unit_values[ru.id][NkCostValueType.COST].monthly_amounts = monthly_amounts
            self.rental_unit_values[ru.id][NkCostValueType.COST].amount = sum(monthly_amounts)

    def split_costs(self):
        self._calculate_weights()
        self._aggregate_monthly_amounts()

    def to_json(self):
        data = super().to_json()
        data["fee_per_unit"] = self.fee_per_unit
        data["fee_per_person"] = self.fee_per_person
        data["fixed_fees"] = self.fixed_fees
        return data

    def _from_json(self, data):
        self.fee_per_unit = data.get("fee_per_unit")
        self.fee_per_person = data.get("fee_per_person")
        self.fixed_fees = data.get("fixed_fees")


class NkTotalCostContractFactor(NkTotalCost):
    """Total costs distributed according to contract factors from a CSV file.

    Instead of using object weights (area, volume, etc.), the usage weights
    are read from a CSV file that specifies a factor for each rental unit and
    contract period. The factor is prorated per month based on the number of
    days in the month relative to the total period length.
    """

    cost_type_id = "total_contract_factor"

    def __init__(self, report_generator: "NkReportGenerator", cost_config: dict):
        # Prevent parent from setting up area/volume usage
        config_copy = dict(cost_config)
        config_copy["object_weights"] = "contract_factor"
        super().__init__(report_generator, config_copy)
        self.rental_unit_usage = "contract_factor"
        measurements_config = cost_config.get("measurement_data")
        if measurements_config:
            self.measurement_data = NkMeasurementDataContractFactors(
                report_generator, measurements_config
            )
        else:
            self.measurement_data = None

    def load_input_data(self):
        if self.measurement_data:
            self.measurement_data.load()
            for warning in self.measurement_data.warnings:
                self.generator.add_warning(warning[0], warning[1])
            self._validate_all_rental_units_have_data()
        super().load_input_data()

    def split_costs(self):
        """Split costs by weights, but do not split USAGE since it IS the weight."""
        self._calculate_weights()
        self._split_cost(NkCostValueType.COST, NkCostValueType.WEIGHT)

    def _validate_all_rental_units_have_data(self):
        if not self.measurement_data:
            return
        for ru in self.generator.rental_units:
            if ru.is_virtual:
                continue
            if ru.id not in self.measurement_data.data:
                raise ValueError(
                    f"No contract factor data for rental unit {ru.name} (ID: {ru.id})"
                )

    def get_rental_unit_weights(self, ru):
        """Return monthly weights derived from contract factors."""
        if ru.is_virtual:
            return self.generator.num_months * [0.0]
        if not self.measurement_data:
            return self.generator.num_months * [0.0]
        return self._compute_monthly_weights(ru)

    def _compute_monthly_weights(self, ru):
        weights = []
        for month in range(self.generator.num_months):
            period = self.measurement_data.get_period_for_month(ru.id, month)
            if period is None:
                raise ValueError(
                    f"No factor found for rental unit {ru.id} in month {month}"
                )

            factor = period["factor"]
            date_range = self.generator.dates[month]
            month_start = date_range["start"]
            month_end = date_range["end"]
            period_start = period["date_from"]
            period_end = period["date_to"]

            days_in_month = (month_end - month_start).days + 1
            days_in_period = (period_end - period_start).days + 1

            weight = factor / days_in_period * days_in_month
            weights.append(weight)
        return weights

    def to_json(self):
        data = super().to_json()
        data["measurement_data"] = {
            "file": self.measurement_data.file if self.measurement_data else None,
            "headers": self.measurement_data.headers if self.measurement_data else {},
        }
        return data

    def _from_json(self, data):
        super()._from_json(data)
        measurement_data = data.get("measurement_data", {})
        self.measurement_data = None
        if measurement_data.get("file"):
            self.measurement_data = NkMeasurementDataContractFactors(
                self.generator, measurement_data
            )

    @staticmethod
    def generate_csv_template(generator, cost_names):
        """Generate a CSV template for contract factor input.

        Returns a CSV string with one row per rental unit and contract period.
        """
        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output, delimiter=";", lineterminator="\n")

        # Header
        header = [
            "Liegenschaft",
            "Mietobjekt ID",
            "Mietobjekt Bezeichnung",
            "Vertrag ID",
            "Mietparteien",
            "Datum von",
            "Datum bis",
        ]
        for cost_name in cost_names:
            header.append(cost_name)
        writer.writerow(header)

        # Data rows
        from geno.models import Contract as GenoContract

        for ru in generator.rental_units:
            if ru.is_virtual:
                continue

            periods = _get_contract_periods_for_rental_unit(generator, ru)
            for period in periods:
                contract_id = period["contract_id"]
                if contract_id == 0:
                    parties = "LEERSTAND"
                else:
                    try:
                        geno_contract = GenoContract.objects.get(id=contract_id)
                        parties = str(geno_contract)
                    except GenoContract.DoesNotExist:
                        parties = "LEERSTAND"

                row = [
                    generator.building.name if generator.building else "",
                    ru.id,
                    ru.label or ru.name,
                    contract_id,
                    parties,
                    period["date_from"].strftime("%d.%m.%Y"),
                    period["date_to"].strftime("%d.%m.%Y"),
                ]
                # Empty factor columns
                for _cost_name in cost_names:
                    row.append("")
                writer.writerow(row)

        # Warning note
        writer.writerow([])
        writer.writerow(
            [
                "ACHTUNG: Es dürfen nur die Spalten mit den Anteilen verändert werden! "
                "Andere Änderungen wie z.B. die Daten müssen in Cohiva gemacht werden."
            ]
        )

        return output.getvalue()


def _get_contract_by_id(generator, contract_id):
    for contract in generator.contracts:
        if contract.id == contract_id:
            return contract
    return None


def _get_contract_periods_for_rental_unit(generator, ru):
    """Determine contract periods for a rental unit within the billing period.

    Returns a list of dicts with keys: contract_id, date_from, date_to.
    For vacant periods (virtual contracts), contract_id is 0.
    """
    periods = []
    if not generator.dates:
        return periods

    current_contract_id = None
    period_start = None

    for month_index, date_range in enumerate(generator.dates):
        assigned_contract = ru.get_assigned_contract_for_month(month_index)
        if assigned_contract and assigned_contract.is_virtual:
            contract_id = 0
        else:
            contract_id = assigned_contract.id if assigned_contract else 0

        if contract_id != current_contract_id:
            # Finish previous period
            if current_contract_id is not None:
                prev_date_range = generator.dates[month_index - 1]
                periods.append(
                    {
                        "contract_id": current_contract_id,
                        "date_from": period_start,
                        "date_to": prev_date_range["end"],
                    }
                )
            # Start new period
            current_contract_id = contract_id
            period_start = date_range["start"]

    # Finish last period
    if current_contract_id is not None:
        periods.append(
            {
                "contract_id": current_contract_id,
                "date_from": period_start,
                "date_to": generator.dates[-1]["end"],
            }
        )

    return periods

# ------------------------------------------------------------------------ #
#                                  MODULES                                 #
# ------------------------------------------------------------------------ #

# built-in modules
from __future__ import annotations
import csv
import math
import warnings
import datetime
from pathlib import Path
from calendar import monthrange
from typing import TYPE_CHECKING

# third-party modules

# local modules
from ..imugi import IdfObject
from ..common import Setting
from .construction import Construction
from .profile import (
    Schedule,
    ScheduleType,
)
from ..constants import THERMAL
from .hvac import AirHandlingUnit

if TYPE_CHECKING:
    from .shape import Zone
    from .model import EnergyModel

# ---------------------------------------------------------------------------- #
#                                    CLASSES                                   #
# ---------------------------------------------------------------------------- #

class EnergyPlusWeather:

    # EnergyPlus 26.2, Auxiliary Programs: EPW data dictionary.
    # https://energyplus.readthedocs.io/en/v26.2.0/auxiliary-programs/auxiliary-programs.html
    # Keep the EPW units, original source years and end-of-hour clock.
    COLUMNS = (
        "year", "month", "day", "hour", "minute", "data_source_flags",
        "dry_bulb_temperature", "dew_point_temperature",
        "relative_humidity", "atmospheric_pressure",
        "extraterrestrial_horizontal_radiation", "extraterrestrial_direct_normal_radiation",
        "horizontal_infrared_radiation", "global_horizontal_radiation",
        "direct_normal_radiation", "diffuse_horizontal_radiation",
        "global_horizontal_illuminance", "direct_normal_illuminance",
        "diffuse_horizontal_illuminance", "zenith_luminance",
        "wind_direction", "wind_speed", "total_sky_cover", "opaque_sky_cover",
        "visibility", "ceiling_height", "present_weather_observation",
        "present_weather_codes", "precipitable_water", "aerosol_optical_depth",
        "snow_depth", "days_since_last_snow", "albedo",
        "liquid_precipitation_depth", "liquid_precipitation_quantity",
    )

    # ISO 13370:2017, Table 7, category 2 when soil type is unknown.
    # https://www.iso.org/standard/65716.html
    SOIL_CONDUCTIVITY = 2.0
    SOIL_DENSITY = 2000.0
    SOIL_SPECIFIC_HEAT = 1000.0
    SOIL_DEPTH = 0.5  # ISO 13370:2017 Annex F [m]

    def __init__(self, epw_path:str|Path) -> None:

        self.path = Path(epw_path)
        with open(self.path, encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file)
            header = [next(reader, []) for _ in range(8)]
            rows = [row for row in reader if row]

        if (
            any(not row for row in header)
            or header[0][0] != "LOCATION"
            or header[3][0] != "GROUND TEMPERATURES"
            or header[7][0] != "DATA PERIODS"
            or len(header[0]) != 10
        ):
            raise ValueError("Invalid EPW header.")
        if any(len(row) != len(self.COLUMNS) for row in rows):
            raise ValueError("Invalid EPW hourly data record.")

        self.header = {row[0]: tuple(row[1:]) for row in header}
        location = header[0]
        self.location = {
            "city": location[1],
            "state": location[2],
            "country": location[3],
            "source": location[4],
            "wmo": location[5],
            "latitude": float(location[6]),
            "longitude": float(location[7]),
            "time_zone": float(location[8]),
            "elevation": float(location[9]),
        }

        self._rows = rows
        self._data = None
        temperatures = [[] for _ in range(12)]
        for row in rows:
            try:
                month = float(row[1])
                temperature = float(row[6])
            except ValueError:
                raise ValueError("Invalid or missing EPW month or outdoor dry-bulb temperature.")
            if month not in range(1, 13) or not -70 <= temperature <= 70:
                raise ValueError("Invalid or missing EPW month or outdoor dry-bulb temperature.")
            temperatures[int(month)-1].append(temperature)
        self.monthly_hours = tuple(len(values) for values in temperatures)
        for m, hours in enumerate(self.monthly_hours, start=1):
            expected = monthrange(2025, m)[1] * 24
            allowed = (expected, expected + 24) if m == 2 else (expected,)
            if hours not in allowed:
                raise ValueError(f"EPW requires a complete hourly year; month {m} has {hours} records.")

        self.monthly_outdoor_temperatures = tuple(sum(values) / len(values) for values in temperatures)

        # Retain all depths' monthly temperatures, not just the deepest mean.
        fields = header[3]
        count = int(fields[1])
        if count < 0 or len(fields) != 2 + 16 * count:
            raise ValueError("Invalid EPW ground temperature record.")
        self.ground_temperatures = {}
        for index in range(count):
            start = 2 + 16 * index
            depth = float(fields[start])
            values = tuple(float(v) for v in fields[start+4:start+16])
            if not math.isfinite(depth) or depth <= 0 or any(not math.isfinite(v) or not -70 <= v <= 70 for v in values):
                raise ValueError("Invalid or missing EPW ground temperatures.")
            self.ground_temperatures[depth] = values

    @property
    def data(self):
        # Full hourly DataFrame is optional; the simulation uses native monthly data.
        if self._data is None:
            import pandas as pd
            self._data = pd.DataFrame(self._rows, columns=self.COLUMNS)
            for column in self.COLUMNS:
                if column not in ("data_source_flags", "present_weather_codes"):
                    self._data[column] = pd.to_numeric(self._data[column], errors="coerce")
        return self._data

    @property
    def annual_ground_temperature(self) -> float:

        # Use the deepest available annual mean, not seasonal shallow soil
        # temperature as a borehole fluid-temperature prediction.
        values = (
            self.ground_temperatures[max(self.ground_temperatures)]
            if self.ground_temperatures else self.monthly_outdoor_temperatures
        )
        return sum(v*n for v,n in zip(values,self.monthly_hours)) / sum(self.monthly_hours)

    def get_monthly_river_temperatures(self) -> tuple[float, ...]:

        # Punzet et al. (2012), Journal of Hydrometeorology.
        # https://doi.org/10.1175/JHM-D-11-0138.1
        # Application with rounded global coefficients: https://pmc.ncbi.nlm.nih.gov/articles/PMC11665863/
        return tuple(32 / (1 + math.exp(1.94 - 0.13*t)) for t in self.monthly_outdoor_temperatures)

    def get_water_source_temperatures(self) -> tuple[tuple[float, ...], tuple[float, ...]]:

        # Idealized closed-loop water exchanger: representative 2 K approach.
        # ASHRAE Handbook 2023 HVAC Applications, Ch. 35.
        # https://handbook.ashrae.org/Handbooks/A23/SI/A23_Ch35/a23_ch35_si.aspx
        river = self.get_monthly_river_temperatures()
        return tuple(t-2 for t in river), tuple(t+2 for t in river)

    def get_ground_source_temperatures(self) -> tuple[float, float]:

        # Vertical closed-loop geothermal: representative operation offsets.
        # Nam (2014), regional GSHP simulation, Table 2.
        # https://www.kieae.kr/_PR/view/index.php?aidx=2572&bidx=214
        temperature = self.annual_ground_temperature
        return temperature-5, temperature+6

    @staticmethod
    def get_iso_ground_geometry(zones:list[Zone]) -> tuple[float, float, float]|None:

        # ISO 13370: slab area and exposed perimeter of the zone geometry.
        # Use existing dragon surfaces; GRM removes exterior @open walls (Q4).
        # Missing opening lengths cannot be reconstructed. P is the available
        # exterior-wall length, not an exact perimeter for such open models.
        # Only flat, ground-contact slabs without ground walls are supported.
        ground_zones = [
            zone for zone in zones
            if any(srf.type == "floor" and srf.boundary == "ground" for srf in zone.surface)
        ]
        if not ground_zones:
            return None
        if any(srf.type == "wall" and srf.boundary == "ground" for zone in zones for srf in zone.surface):
            return None
        floors = [
            srf for zone in ground_zones for srf in zone.surface
            if srf.type == "floor" and srf.boundary == "ground"
        ]
        elevations = [v.z for srf in floors for v in srf.vertex]
        if not math.isclose(min(elevations), max(elevations), abs_tol=1e-6):
            return None

        area = sum(srf.area for srf in floors)
        exterior_walls = [
            srf for zone in ground_zones for srf in zone.surface
            if srf.type == "wall" and srf.boundary == "outdoors"
        ]
        if any(srf.height <= 0 for srf in exterior_walls):
            return None
        widths = [srf.area / srf.height for srf in exterior_walls]
        perimeter = sum(widths)
        if area <= 0 or perimeter <= 0:
            return None

        # Use actual resolved layers; keep the representative 0.3 m
        # assumption only if the wall has no usable layer construction.
        wall_thickness = sum(
            width * (srf.construction.thickness
                if isinstance(srf.construction, Construction) and srf.construction.layers else 0.3)
            for srf,width in zip(exterior_walls,widths)
        ) / perimeter
        return area, perimeter, wall_thickness

    def get_iso_ground_indoor_temperatures(self, zones:list[Zone]) -> tuple[float,...]:

        # The virtual ground boundary needs monthly room-temperature estimates.
        # EPlusSimple assumption: clip the outdoor monthly mean by the available
        # zone heating/cooling setpoints during available hours; use the
        # outdoor proxy for an unconditioned month or zone. Assume the
        # occupied-period estimate represents the monthly indoor environment
        # (not instantaneous cooling to outdoors overnight). Area-weight it.
        monthly_outdoor_temperatures = self.monthly_outdoor_temperatures
        totals = [0.0] * 12
        total_area = 0.0
        cached = {}
        for zone in zones:
            area = sum(srf.area for srf in zone.surface if srf.type == "floor" and srf.boundary == "ground")
            if area <= 0:
                continue
            total_area += area
            profile = zone.profile
            heating = zone.is_conditioned and zone.supply.heatable and profile.heating_setpoint is not None
            cooling = zone.is_conditioned and zone.supply.coolable and profile.cooling_setpoint is not None
            key = (profile.name,heating,cooling)
            if key not in cached:
                if not (heating or cooling):
                    cached[key] = monthly_outdoor_temperatures
                else:
                    availability = profile.hvac_availability.dayschedules
                    heating_days = profile.heating_setpoint.dayschedules if heating else None
                    cooling_days = profile.cooling_setpoint.dayschedules if cooling else None
                    monthly_totals = [0.0] * 12
                    counts = [0] * 12
                    for d,date in enumerate(Schedule.TIME_TUPLE):
                        month = date.month - 1
                        for step,active in enumerate(availability[d].data):
                            temp = monthly_outdoor_temperatures[month]
                            if not active:
                                continue
                            if heating:
                                temp = max(temp,heating_days[d].data[step])
                            if cooling:
                                temp = min(temp,cooling_days[d].data[step])
                            monthly_totals[month] += temp
                            counts[month] += 1
                    cached[key] = tuple(v/n if n else monthly_outdoor_temperatures[m] for m,(v,n) in enumerate(zip(monthly_totals,counts)))
            for month,temp in enumerate(cached[key]):
                totals[month] += temp * area

        return tuple(v/total_area for v in totals) if total_area else monthly_outdoor_temperatures

    def get_iso_ground_boundary(self,
        ground_geometry:tuple[float, float, float],
        resistance:float,
        monthly_indoor_temperatures:tuple[float, ...],
        ) -> tuple[float, tuple[float, ...]]:

        """Return virtual soil resistance [m2 K/W] and monthly boundary temperatures [C]."""
        indoor = monthly_indoor_temperatures
        outdoor = self.monthly_outdoor_temperatures
        if any(len(t) != 12 or not all(math.isfinite(v) for v in t) for t in (indoor,outdoor)):
            raise ValueError("Expected 12 finite monthly indoor and outdoor temperatures.")

        area, perimeter, wall_thickness = ground_geometry
        if min(area, perimeter, wall_thickness) <= 0:
            raise ValueError("Invalid slab-on-ground geometry.")

        conductivity = self.SOIL_CONDUCTIVITY
        density = self.SOIL_DENSITY
        specific_heat = self.SOIL_SPECIFIC_HEAT
        soil_depth = self.SOIL_DEPTH
        rsi, rse = 0.17, 0.04  # ISO 6946 horizontal floor, downward flow
        characteristic_dimension = 2 * area / perimeter
        penetration_depth = math.sqrt(31536000 * conductivity / (math.pi * density * specific_heat))
        days = [monthrange(Setting.DEFAULT_YEAR, m)[1] for m in range(1,13)]
        indoor_mean = sum(t*n for t,n in zip(indoor,days)) / sum(days)
        outdoor_mean = sum(t*n for t,n in zip(outdoor,days)) / sum(days)

        # ISO 13370:2007 9.1 / ISO 13370:2017 7.1: area-related steady transmittance.
        equivalent_thickness = wall_thickness + conductivity * (rsi + resistance + rse)
        if equivalent_thickness < characteristic_dimension:
            u = (
                2 * conductivity / (math.pi * characteristic_dimension + equivalent_thickness)
                * math.log1p(math.pi * characteristic_dimension / equivalent_thickness)
            )
        else:
            u = conductivity / (0.457 * characteristic_dimension + equivalent_thickness)

        # ISO 13370:2017 H.4.1 / H.4.2 (also 2007 Annex F.4).
        # UK official Home Energy Model reference implementation:
        # https://github.com/communitiesuk/epb-home-energy-model/blob/c4cbba83e497834c353b84529e4a81c3be8482fa/src/core/space_heat_demand/building_element.rs#L958-L975
        hpi = conductivity / equivalent_thickness * math.sqrt(2 / ((1 + penetration_depth/equivalent_thickness)**2 + 1))
        hpe = 0.37 * perimeter/area * conductivity * math.log1p(penetration_depth/equivalent_thickness)
        # ISO 13370:2017 C.4, explicitly used by Annex F.2: monthly averages (alpha=beta=0).
        # https://previewnorm.com/iso/ISO%2013370-2017%20PDF.pdf#page=38
        # No separate edge thermal bridge is defined in GRM. Actual transient response
        # is calculated by EnergyPlus in the original floor and 0.5 m soil layer.
        heat_fluxes = [
            u * (indoor_mean - outdoor_mean) + hpi * (ti - indoor_mean) + hpe * (outdoor_mean - te)
            for ti,te in zip(indoor,outdoor)
        ]

        # ISO 13370:2017 Annex F (F.1, F.2): virtual resistance and prescribed monthly boundary.
        # https://previewnorm.com/iso/ISO%2013370-2017%20PDF.pdf#page=48
        virtual_resistance = 1/u - rsi - resistance - soil_depth/conductivity
        virtual_temperatures = [t - q/u for t,q in zip(indoor,heat_fluxes)]
        return virtual_resistance, tuple(virtual_temperatures)

    def to_idf_ground_boundary_object(self,
        surface_name:str,
        ground_geometry:tuple[float, float, float],
        resistance:float,
        monthly_indoor_temperatures:tuple[float, ...],
        ) -> list[IdfObject]:

        # ISO 13370:2017 Annex F.1/F.2. Return new objects only.
        virtual_resistance, virtual_temperatures = self.get_iso_ground_boundary(
            ground_geometry, resistance, monthly_indoor_temperatures,
        )
        if virtual_resistance <= 0:
            warnings.warn(f"ISO 13370 skipped {surface_name}: nonpositive virtual soil resistance.")
            return []

        soil_name = "EPS_ISO13370_SOIL"
        virtual_name = f"EPS_ISO13370_R:{surface_name}"
        schedule_name = f"EPS_ISO13370_T:{surface_name}"
        boundary_name = f"EPS_ISO13370_BC:{surface_name}"

        fields = [schedule_name, ScheduleType.TEMPERATURE.idf_objname]
        for month, temperature in enumerate(virtual_temperatures,1):
            day = monthrange(Setting.DEFAULT_YEAR, month)[1]
            fields.extend([f"Through: {month}/{day}", "For: AllDays", "Until: 24:00", temperature])

        return [
            IdfObject("Material", [
                soil_name, "MediumRough", self.SOIL_DEPTH, self.SOIL_CONDUCTIVITY,
                self.SOIL_DENSITY, self.SOIL_SPECIFIC_HEAT, 0.9, 0.7, 0.7,
            ]),
            IdfObject("Material:NoMass", [virtual_name, "MediumRough", virtual_resistance, 0.9, 0.7, 0.7]),
            IdfObject("Schedule:Compact", fields),
            IdfObject("SurfaceProperty:OtherSideCoefficients", [boundary_name, 0, 1, 1, 0, 0, 0, 0, schedule_name]),
        ]

    def get_steady_state_loads(self, em:EnergyModel, *, as_dataframe:bool=True) -> dict:
        """Approximate signed hourly design loads in W; 8760 rows per conditioned zone."""

        data = [row for row in self._rows if not (int(row[1]) == 2 and int(row[2]) == 29)]
        if len(data) != 365*24:
            raise ValueError("Sizing period selection requires 365 hourly days.")
        temperature = [float(row[6]) for row in data]
        ghi = [float(row[13]) for row in data]
        dni = [float(row[14]) for row in data]
        dhi = [float(row[15]) for row in data]
        ground = [self.monthly_outdoor_temperatures[int(row[1])-1] for row in data]

        # NOAA General Solar Position Calculations: hourly midpoint.
        # https://gml.noaa.gov/grad/solcalc/solareqns.PDF
        phi = math.radians(self.location["latitude"])
        sun = []
        for i in range(8760):
            day, hour = i//24, i%24+.5
            g = 2*math.pi/365*(day+(hour-12)/24)
            eq = 229.18*(.000075+.001868*math.cos(g)-.032077*math.sin(g)-.014615*math.cos(2*g)-.040849*math.sin(2*g))
            dec = .006918-.399912*math.cos(g)+.070257*math.sin(g)-.006758*math.cos(2*g)+.000907*math.sin(2*g)-.002697*math.cos(3*g)+.00148*math.sin(3*g)
            ha = math.radians((hour*60+eq+4*self.location["longitude"]-60*self.location["time_zone"])/4-180)
            sun.append((
                -math.cos(dec)*math.sin(ha),
                math.cos(phi)*math.sin(dec)-math.sin(phi)*math.cos(dec)*math.cos(ha),
                math.sin(phi)*math.sin(dec)+math.cos(phi)*math.cos(dec)*math.cos(ha),
            ))
        az = math.radians(em.north_axis)
        solcache, pcache = {}, {}
        loads = {}
        for zone in em.conditioned_zones:
            profile = zone.profile
            area = zone.floor_area
            if area <= 0:
                continue
            height = max(v.z for s in zone.surface for v in s.vertex)-min(v.z for s in zone.surface for v in s.vertex)
            key = id(profile)
            if key not in pcache:
                pcache[key] = tuple(
                    [v for day in schedule.dayschedules for v in day.data[5::6]]
                    if isinstance(schedule, Schedule) else [0.0]*8760
                    for schedule in (
                        profile.hvac_availability, profile.heating_setpoint,
                        profile.cooling_setpoint, profile.occupant,
                        profile.lighting, profile.equipment,
                    )
                )
            availability, heatset, coolset, occupant, lighting, equipment = pcache[key]
            active = [v>0 for v in availability]
            if not any(active):
                continue
            ua = ug = 0.
            solar = [0.0]*8760
            for surface in zone.surface:
                if surface.boundary not in ("outdoors","ground") or not isinstance(surface.construction,Construction):
                    continue
                # Nominal opaque surface films: Rsi 0.13 + Rse 0.04 (m2 K/W).
                u = 1/(1/surface.construction.U+.17)
                if surface.boundary == "ground":
                    ug += u*surface.area
                    continue
                x,y,z = surface.normal.x,surface.normal.y,surface.normal.z
                normal = (round(x*math.cos(az)+y*math.sin(az),8),round(-x*math.sin(az)+y*math.cos(az),8),round(z,8))
                if normal not in solcache:
                    nx,ny,nz = normal
                    solcache[normal] = [
                        direct*max(0,sx*nx+sy*ny+sz*nz)*(sz>0)+diffuse*(1+nz)/2+.2*global_rad*(1-nz)/2
                        for (sx,sy,sz),direct,diffuse,global_rad in zip(sun,dni,dhi,ghi)
                    ]
                ar = max(0,surface.area-sum(w.area for w in surface.window)-sum(d.area for d in surface.door))
                ua += u*ar+sum(w.area*w.glazing.U for w in surface.window)+sum(d.area*d.construction.U for d in surface.door)
                absorptance = getattr(surface.construction.layers[0].material,"solar_absorptance",.6)
                coefficient = .04*absorptance*u*ar+sum(w.area*w.glazing.G for w in surface.window)
                solar = [old+rad*coefficient for old,rad in zip(solar,solcache[normal])]
            qinf = zone.infiltration*area*height/3600
            erv = [s for s in zone.supply.systems if isinstance(s,AirHandlingUnit)] or ([zone.ventilation] if zone.ventilation else [])
            eh = sum(o.heating_efficiency for o in erv)/len(erv) if erv else 0.
            ec = sum(o.cooling_efficiency for o in erv)/len(erv) if erv else 0.
            heating, cooling = [], []
            for t,g,h,c,o,l,e,r in zip(temperature,ground,heatset,coolset,occupant,lighting,equipment,solar):
                qoa = .0083*o*area
                # Sensible fraction 0.6 is a screening assumption; no latent load.
                gain = (o*THERMAL.PEOPLE_ACTIVITY_LEVEL.value*.6+l*(zone.light_density or 0)+e)*area+r
                cooling.append(ua*(t-c)+ug*(g-c)+1.2*1006*(qinf+qoa*(1-ec))*(t-c)+gain)
                # ASHRAE Fundamentals Ch.18: gross heating loss, simplified peak screen.
                # https://handbook.ashrae.org/Handbooks/F25/SI/F25_Ch18/F25_Ch18_si.aspx
                heating.append(ua*(h-t)+ug*(h-g)+1.2*1006*(qinf+qoa*(1-eh))*(h-t))
            heatable, coolable = zone.supply.heatable, zone.supply.coolable
            loads[zone.name] = {
                "outdoor_temperature":temperature,
                "cooling_setpoint":coolset,
                "hvac_available":active,
                "heating_available":[v and heatable for v in active],
                "cooling_available":[v and coolable for v in active],
                "heating":heating,
                "cooling":cooling,
            }
        if as_dataframe:
            import pandas as pd
            return {name:pd.DataFrame(values) for name,values in loads.items()}
        return loads
    
    def get_sizing_period_objects(self, em:EnergyModel) -> list[IdfObject]:
        """Select one heating and two cooling design dates, using the actual calendar."""

        selected = [False]*365
        for data in self.get_steady_state_loads(em,as_dataframe=False).values():
            active = data["hvac_available"]
            active_days = [any(active[i:i+24]) for i in range(0,8760,24)]
            candidates = []
            for loads, mask in (
                (data["heating"],data["heating_available"]),
                (data["cooling"],[a and t>=c for a,t,c in zip(data["cooling_available"],data["outdoor_temperature"],data["cooling_setpoint"])]),
                (data["cooling"],[a and t<c for a,t,c in zip(data["cooling_available"],data["outdoor_temperature"],data["cooling_setpoint"])]),
            ):
                indices = [i for i,value in enumerate(mask) if value]
                if indices:
                    # max preserves the first index on a tie, as numpy.argmax.
                    candidates.append(max(indices,key=loads.__getitem__)//24)
            for day in candidates:
                lo,hi = max(0,day-7),min(364,day+7)
                within = [i for i in range(lo,hi+1) if active_days[i]]
                if within:
                    selected[within[0]:within[-1]+1] = [True]*(within[-1]-within[0]+1)
        base = datetime.date(Setting.DEFAULT_YEAR,1,1)
        edges = [i for i in range(366) if (selected[i] if i<365 else False) != (selected[i-1] if i>0 else False)]
        periods = []
        for i,(start,stop) in enumerate(zip(edges[::2],edges[1::2]),1):
            begin = base+datetime.timedelta(days=start)
            end = base+datetime.timedelta(days=stop-1)
            periods.append(IdfObject("SizingPeriod:WeatherFileDays",[
                f"PhysicalDesign{i}",begin.month,begin.day,end.month,end.day,begin.strftime("%A"),
            ]))
        return periods


# ---------------------------------------------------------------------------- #
#                                    MODULES                                   #
# ---------------------------------------------------------------------------- #

# built-in modules
from enum    import Enum
from pathlib import Path

# third-party modules

# local modules

# ---------------------------------------------------------------------------- #
#                           PACKAGE-RELATED VARIABLES                          #
# ---------------------------------------------------------------------------- #

class Directory:
    
    # root directories
    _MODULE_ROOT  = Path(__file__).resolve().parent
    _PACKAGE_ROOT = Path(__file__).resolve().parents[2]
    
    # subdirectories
    _DATA_DIR    = _MODULE_ROOT / "_data"
    
    # data directories
    WEATHER_META_DIR = _DATA_DIR / "weather"
    WEATHER_DATA_DIR = _PACKAGE_ROOT / "runtime" / "Weather" / "TMY"
    PROFILE_DIR      = _DATA_DIR / "profile"
    CONSTRUCTION_DIR = _DATA_DIR / "construction"


class PackageInfo:
    
    NAME    = "epsimple"
    VERSION = (0,10,1)
    REQUIRED_PYTHON = (3,12)
    

# ---------------------------------------------------------------------------- #
#                           COEFFICIENTS: ENGINEERING                          #
# ---------------------------------------------------------------------------- #

class Unit(float, Enum):
    
    # length
    MM_TO_M = 1/1000
    M_TO_MM = 1000
    
    # ratio
    FRACTION_TO_PERCENT = 100
    PERCENT_TO_FRACTION = 1/100
    
    # power
    W_TO_KW = 1/1000
    
    # infiltration
    ACH50_TO_ACH = 0.07    
    
    # VOLUME FLOW RATE
    M3_PER_S_TO_CMH = 3600
    CMH_TO_M3_PER_S = 1/3600
    
class ConvectionHeatTransfer(float, Enum):
    
    IN  = 1/0.110 # 거실의 실내표면열전달저항 (건축물의 에너지절약설계기준 [별표 5])
    OUT = 1/0.043 # 거실의 실외(직접외기)표면열전달저항 (건축물의 에너지절약설계기준 [별표 5])
    
# ---------------------------------------------------------------------------- #
#           COEFFICIENT: REGULATIONS, STANDARDS, DOMESTIC STATISTICS           #
# ---------------------------------------------------------------------------- #
    
class HHV2LHV(float, Enum): # LHV / HHV

    # 「에너지법 시행규칙」 제5조제1항 [별표] 에너지열량 환산기준 (2022.11.21. 개정). https://www.law.go.kr/DRF/flDownload.do?flSeq=156772313
    # 도시가스: MJ/Nm3; LPG(프로판): MJ/kg; 등유: MJ/L.
    # 목재펠릿: 한국대기환경학회지 제33권 제4호(2017). https://jekosae.or.kr/_common/do.php?a=full&aidx=11435&b=12&bidx=860
    ELECTRICITY     = 1.0
    NATURALGAS      = 38.5 / 42.7
    LPG             = 46.2 / 50.2
    OIL             = 34.1 / 36.6
    BIOMASS         = 4157 / 4500
    DISTRICTHEATING = 1.0
    DISTRICTCOOLING = 1.0


class Site2Source(float, Enum): # kWh (fuel: HHV) -> primary kWh

    # 「제로에너지건축물 인증제도 운영규정」 1차에너지 환산계수.
    # https://www.law.go.kr/schlPubRulInfoP.do?schlPubRulSeq=2200000155049
    # https://zeb.energy.or.kr/BC/BC07/BC07_01_001.do
    ELECTRICITY     = 2.75
    NATURALGAS      = 1.1
    LPG             = 1.1
    OIL             = 1.1
    BIOMASS         = 1.1
    DISTRICTHEATING = 0.728
    DISTRICTCOOLING = 0.937


class Site2CO2(float, Enum): # kWh (fuel: HHV) -> kgCO2eq

    # 한국에너지공단 EG-TIPS / 온실가스종합정보센터, 2025년 승인 국가 전력배출계수.
    # 전력 소비단 2021–2023년 평균: tCO2eq/MWh = kgCO2eq/kWh.
    ELECTRICITY     = 0.4330

    # 「공공부문 온실가스 목표관리 운영 등에 관한 지침」
    # 별표4 pp.1–3: 연료 사용량 × 순발열량(LHV) × 온실가스 배출계수;
    # 별표4 참고1 p.9: 연료별 발열량;
    # 참고2 pp.10–11: 상업·공공 부문 고정연소 배출계수.
    # https://www.law.go.kr/LSW/flDownload.do?flSeq=158424375
    NATURALGAS      = round(0.2024496 * HHV2LHV.NATURALGAS, 4)
    LPG             = round(0.2276496 * HHV2LHV.LPG       , 4)
    OIL             = round(0.2602656 * HHV2LHV.OIL       , 4)
    BIOMASS         = round(0.027144  * HHV2LHV.BIOMASS   , 4)

    # 한국지역난방공사 2024년 지사별 열공급 간접배출계수와 2026년 3분기 공급량 가중.
    DISTRICTHEATING = 0.1322

    # 한국에너지공단 ECO2_2025V1_1014 (2025.09.05.), Co2배출계수.
    DISTRICTCOOLING = 0.1400


class Site2Cost(float, Enum): # kWh (fuel: HHV) -> won

    # 한국전력공사 2025년 계약종별 전력 판매실적: 주택용·일반용·교육용 평균 판매단가
    # https://www.data.go.kr/data/15053175/fileData.do
    ELECTRICITY     = 166.32

    # 국가에너지통계종합정보시스템(KESIS) 2025년 도시가스 주택·일반·업무용 평균 가격
    # (22.3 + 21.8 + 22.2)/3 * 3.6 = 79.56 won/kWh (HHV).
    # https://kesis.keei.re.kr/pdfOpen.es?bid=0018&list_no=2534&seq=1#page=27
    NATURALGAS      =  79.56

    # 국가에너지통계종합정보시스템(KESIS)/석유정보망(PETRONET) 2025년 LPG·등유 연간 가격, HHV 환산.
    # LPG 2501.9 won/kg / (50.2 MJ/kg / 3.6 MJ/kWh).
    # Kerosene 1313.6 won/L / (36.6 MJ/L / 3.6 MJ/kWh).
    # https://kesis.keei.re.kr/pdfOpen.es?bid=0013&list_no=2532&seq=1#page=101
    LPG             = 179.42
    OIL             = 129.21

    # 산림청 2024년 목재펠릿 평균 판매가(444원/kg)
    # 국회 재정경제기획위원회 「조세특례제한법 일부개정법률안 검토보고」(의안 2218730, 2026.7.)
    BIOMASS         =  84.84

    # 한국지역난방공사 2025년 열·냉수 판매단가(2026년 3분기 분기보고서).
    # https://kind.krx.co.kr/external/2026/11/12/000139/20261112000193/11013.htm
    DISTRICTHEATING = 100.52
    DISTRICTCOOLING =  83.62


# ---------------------------------------------------------------------------- #
#                                  CONVENTIONS                                 #
# ---------------------------------------------------------------------------- #

class SpecialTag(str, Enum):
    
    """
    Special tags (to be precise, prefix) are used to indicate special instances,
    by being prepended to an instance ID
    """
    
    # reserved key designator
    RESERVED = "@"
    
    # general
    SPECIAL = "SPECIAL"
    
    # data source
    DB      = "FROM_DB"
    
    # copy
    CLONE    = "CLONE_OF"
    FLIP     = "REVERSED"
    
    # surface & construction
    COOLROOF = "FOR_COOLROOF"
    
    """ representation
    
    Examples
    --------
    >>> f"{SpecialTag.CLONE}"
    $CLONE_OF$:
    
    >>> f"{SpecialTag.CLONE:SURFACE}"
    $CLONE_OF:SURFACE$:
    
    >>> SpecialTag.CLONE
    CLONE_OF
    """
    
    def __format__(self, format_spec:str) -> str:
        suffix = f":{format_spec}" if format_spec else ""
        return f"${self.value}{suffix}$:"
    
    def __str__(self) -> str:
        return self.__format__("")
    
    def __repr__(self) -> str:
        return self.value


class AUTOID_PREFIX(str, Enum):
    
    # construction
    MATERIAL                  = "MTRL"
    SURFACE_CONSTRUCTION      = "CTSF"
    FENESTRATION_CONSTRUCTION = "CTFN"
    
    # hvac
    SOURCE_SYSTEM    = "SRCE"
    LOOP             = "LOOP"
    SUPPLY_SYSTEM    = "SUPL"
    HEAT_STORAGE     = "HSTG"   
    HEAT_EXCHANGER   = "ERVT"
    PV_PANEL         = "PVPN"
    WIND_TURBINE     = "WDTB"
    ELECTRIC_STORAGE = "ESTR"
    FUEL_CELL        = "FLCL"
    
    # lighting
    LIGHTING_SYSTEM = "LGHT"
    # shape
    SURFACE      = "SURF"
    FENESTRATION = "FNST"
    ZONE         = "ZONE"
    
    # profile
    DAY_SCHEDULE = "DYSC"
    RULESET     = "RLST"
    SCHEDULE    = "SCHE"
    PROFILE     = "PRFL"
    
    def __format__(self, format_spec:str) -> str:
        suffix = f":{format_spec}" if format_spec else ""
        return f"{self.value}{suffix}-"
    
    def __str__(self) -> str:
        return self.__format__("")
    
    def __repr__(self) -> str:
        return self.value
    
    
    
    
    
    
    
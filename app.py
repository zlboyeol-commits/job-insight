from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import folium
import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from streamlit_folium import st_folium

# ------------------------------------------------------------
# JOB INSIGHT: 대한민국 지역별 고용·임금 통계 탐색기
# 통계는 CSV에 저장하고, 지도 경계는 공개 GeoJSON을 실행 시 불러옵니다.
# ------------------------------------------------------------

st.set_page_config(page_title="JOB INSIGHT | 지역별 고용 통계", page_icon="📊", layout="wide")

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
EMPLOYMENT_FILE = DATA_DIR / "employment.csv"
WAGE_FILE = DATA_DIR / "wages.csv"

CTPRVN_URL = "https://raw.githubusercontent.com/KnellBalm/kr-admin-geojson/main/ctprvn.geojson"
SIG_URL = "https://raw.githubusercontent.com/KnellBalm/kr-admin-geojson/main/sig.geojson"

PROVINCES = [
    "서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시", "대전광역시",
    "울산광역시", "세종특별자치시", "경기도", "강원특별자치도", "충청북도", "충청남도",
    "전북특별자치도", "전라남도", "경상북도", "경상남도", "제주특별자치도"
]

# 사용자가 요청한 주요 지역만 분석 대상으로 표시합니다.
# 아래의 "인기없음"은 실제 인기 조사 결과가 아니라 프로젝트 화면에서 제외한 지역이라는 뜻입니다.
FOCUS_PROVINCES = [
    "서울특별시", "부산광역시", "인천광역시", "대구광역시",
    "대전광역시", "광주광역시", "울산광역시", "경기도"
]
EXCLUDED_PROVINCES = [p for p in PROVINCES if p not in FOCUS_PROVINCES]

# GeoJSON은 배포 당시의 지역명을 사용할 수 있어 옛 명칭도 함께 비교합니다.
REGION_ALIASES = {
    "강원특별자치도": {"강원특별자치도", "강원도"},
    "전북특별자치도": {"전북특별자치도", "전라북도", "전북도"},
    "세종특별자치시": {"세종특별자치시", "세종시"},
}

CENTERS = {
    "서울특별시": [37.5665, 126.9780], "부산광역시": [35.1796, 129.0756],
    "대구광역시": [35.8714, 128.6014], "인천광역시": [37.4563, 126.7052],
    "광주광역시": [35.1595, 126.8526], "대전광역시": [36.3504, 127.3845],
    "울산광역시": [35.5384, 129.3114], "세종특별자치시": [36.4800, 127.2890],
    "경기도": [37.4138, 127.5183], "강원특별자치도": [37.8228, 128.1555],
    "충청북도": [36.6357, 127.4912], "충청남도": [36.6588, 126.6728],
    "전북특별자치도": [35.7175, 127.1530], "전라남도": [34.8679, 126.9910],
    "경상북도": [36.4919, 128.8889], "경상남도": [35.4606, 128.2132],
    "제주특별자치도": [33.4996, 126.5312]
}

st.markdown("""
<style>
    .stApp { background: #f4f7fb; }
    .block-container { padding-top: 1.2rem; max-width: 1450px; }
    .hero { background: linear-gradient(120deg,#10243d,#1b4965); color: white; padding: 1.35rem 1.6rem; border-radius: 18px; margin-bottom: 1rem; }
    .hero h1 { color: white; margin: 0; font-size: 2.1rem; }
    .hero p { color: #d8e6f2; margin: .4rem 0 0 0; }
    .small-note { color: #667085; font-size: .88rem; }
    .metric-label { color: #65758b; font-size: .9rem; }
    div[data-testid="stMetric"] { background: white; padding: .85rem; border: 1px solid #e5eaf0; border-radius: 12px; }
    section[data-testid="stSidebar"] { background: #eef3f8; }
</style>
<div class="hero">
  <h1>JOB INSIGHT</h1>
  <p>대한민국 지역별 고용·임금 통계를 지도에서 탐색하고 비교하는 데이터 분석 프로젝트</p>
</div>
""", unsafe_allow_html=True)


@st.cache_data(show_spinner=False, ttl=60 * 60 * 24)
def load_csv(path: str) -> pd.DataFrame:
    """CSV 파일을 읽고 필수 열을 확인합니다."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"필수 데이터 파일이 없습니다: {file_path}")
    return pd.read_csv(file_path, encoding="utf-8-sig")


@st.cache_data(show_spinner="행정구역 지도 데이터를 불러오는 중...")
def load_geojson(url: str) -> dict[str, Any] | None:
    """공개 저장소에서 GeoJSON을 내려받습니다. 실패하면 None을 반환합니다."""
    try:
        response = requests.get(url, timeout=18, headers={"User-Agent": "JOB-INSIGHT-Student-Project"})
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or "features" not in data:
            return None
        return data
    except (requests.RequestException, ValueError):
        return None


def safe_number(value: Any) -> float | None:
    """숫자로 변환할 수 없는 값은 None으로 처리합니다."""
    try:
        number = float(value)
        return number if pd.notna(number) else None
    except (TypeError, ValueError):
        return None


def normalize_name(text: str) -> str:
    return str(text).replace(" ", "").strip()


def province_matches(selected: str, geo_name: str) -> bool:
    aliases = REGION_ALIASES.get(selected, {selected})
    return normalize_name(geo_name) in {normalize_name(x) for x in aliases}


def format_count(value: Any) -> str:
    n = safe_number(value)
    return "자료 없음" if n is None else f"{n:,.0f}천 명"


def get_area_row(df: pd.DataFrame, sido: str, sigungu: str) -> pd.Series | None:
    """시도와 시군구가 모두 일치하는 통계 행을 찾습니다."""
    subset = df[(df["sido"] == sido) & (df["sigungu"].map(normalize_name) == normalize_name(sigungu))]
    return None if subset.empty else subset.iloc[0]


def get_wage_row(df: pd.DataFrame, sido: str) -> pd.Series | None:
    subset = df[df["sido"] == sido]
    return None if subset.empty else subset.iloc[0]


def color_for_rate(rate: float | None) -> str:
    if rate is None:
        return "#dce3eb"
    if rate >= 70:
        return "#176b55"
    if rate >= 65:
        return "#3b9875"
    if rate >= 60:
        return "#91c7ab"
    if rate >= 55:
        return "#f2c879"
    return "#e48b78"


def map_country(geo: dict[str, Any], employment: pd.DataFrame):
    fmap = folium.Map(location=[36.2, 127.8], zoom_start=7, tiles="CartoDB positron", control_scale=True)
    def style(feature):
        name = feature.get("properties", {}).get("CTP_KOR_NM", "")
        # 분석 대상 지역은 청록색, 프로젝트에서 제외한 지역은 회색(인기없음)으로 표시합니다.
        fill = "#6f9fb7" if name in FOCUS_PROVINCES else "#c7cdd4"
        return {"fillColor": fill, "color": "#ffffff", "weight": 1.5, "fillOpacity": 0.62}
    layer = folium.GeoJson(
        geo, name="17개 시도", style_function=style,
        highlight_function=lambda feature: {"weight": 3, "color": "#10243d", "fillOpacity": 0.7},
        tooltip=folium.GeoJsonTooltip(fields=["CTP_KOR_NM"], aliases=["시도"], sticky=True),
        popup=folium.GeoJsonPopup(fields=["CTP_KOR_NM"], aliases=["클릭할 지역"])
    )
    layer.add_to(fmap)
    fmap.fit_bounds(layer.get_bounds())
    folium.LayerControl().add_to(fmap)
    return fmap


def map_province(geo: dict[str, Any], selected_sido: str, employment: pd.DataFrame):
    features=[]
    for feature in geo.get("features", []):
        props=feature.get("properties", {})
        sido_name=props.get("SIDO_NM", "")
        if province_matches(selected_sido, sido_name):
            features.append(feature)
    subset_geo={"type":"FeatureCollection", "features":features}
    center=CENTERS.get(selected_sido, [36.3, 127.8])
    fmap=folium.Map(location=center, zoom_start=9, tiles="CartoDB positron", control_scale=True)
    rate_lookup={normalize_name(r["sigungu"]): safe_number(r["employment_rate"]) for _,r in employment[employment["sido"]==selected_sido].iterrows()}
    def style(feature):
        props=feature.get("properties", {})
        nm=props.get("SIG_KOR_NM", "")
        return {"fillColor":color_for_rate(rate_lookup.get(normalize_name(nm))), "color":"#ffffff", "weight":1, "fillOpacity":0.72}
    layer=folium.GeoJson(
        subset_geo, name=f"{selected_sido} 시군구", style_function=style,
        highlight_function=lambda feature: {"weight":3,"color":"#18324d","fillOpacity":0.88},
        tooltip=folium.GeoJsonTooltip(fields=["SIG_KOR_NM","FULL_NM"], aliases=["시군구","전체 지역명"], sticky=True),
        popup=folium.GeoJsonPopup(fields=["SIG_KOR_NM","FULL_NM"], aliases=["시군구","전체 지역명"])
    )
    layer.add_to(fmap)
    if features:
        fmap.fit_bounds(layer.get_bounds())
    folium.LayerControl().add_to(fmap)
    return fmap, len(features)


def show_metric_card(label: str, value: str, help_text: str | None = None):
    st.metric(label, value, help=help_text)


# Load and validate source files.
try:
    employment = load_csv(str(EMPLOYMENT_FILE))
    wages = load_csv(str(WAGE_FILE))
    required = {"sido", "sigungu", "employed_thousand", "employment_rate", "unemployment_rate", "participation_rate"}
    missing = required - set(employment.columns)
    if missing:
        raise ValueError(f"employment.csv 필수 열 누락: {', '.join(sorted(missing))}")
except (FileNotFoundError, pd.errors.ParserError, ValueError) as exc:
    st.error(f"데이터 파일을 읽지 못했습니다. GitHub에 data 폴더가 함께 올라갔는지 확인하세요.\n\n상세 오류: {exc}")
    st.stop()

employment["employment_rate"] = pd.to_numeric(employment["employment_rate"], errors="coerce")
employment["unemployment_rate"] = pd.to_numeric(employment["unemployment_rate"], errors="coerce")
employment["participation_rate"] = pd.to_numeric(employment["participation_rate"], errors="coerce")
wages["monthly_gross_wage_won"] = pd.to_numeric(wages["monthly_gross_wage_won"], errors="coerce")
wages["annualized_reference_won"] = pd.to_numeric(wages["annualized_reference_won"], errors="coerce")

# Dataset coverage: the source survey's statistical geography has 228 municipalities.
record_count = employment[["sido", "sigungu"]].drop_duplicates().shape[0]
coverage = record_count / 228 * 100

with st.sidebar:
    st.markdown("### 메뉴")
    page = st.radio("이동", ["지도에서 지역 찾기", "지역별 고용률 비교", "자료 출처와 한계"], label_visibility="collapsed")
    st.divider()
    st.markdown("### 데이터 현황")
    focus_count = employment[employment["sido"].isin(FOCUS_PROVINCES)][["sido", "sigungu"]].drop_duplicates().shape[0]
    st.metric("주요 지역 고용 통계", f"{focus_count}곳")
    st.caption(f"분석 대상: 8개 시도 · 시군구 {focus_count}곳")
    st.caption("나머지 9개 시도는 요청에 따라 '인기없음'으로 표시하고 분석에서 제외했습니다.")
    st.caption("※ 인기없음은 실제 인기도 통계가 아니라 프로젝트 편의를 위한 제외 표시입니다.")

if page == "지도에서 지역 찾기":
    st.subheader("1. 대한민국 지도에서 시도 선택")
    st.caption("전국 지도에서 시도를 클릭하면 해당 시도의 시군구 지도가 열립니다.")
    ctprvn = load_geojson(CTPRVN_URL)
    sig = load_geojson(SIG_URL)

    if "selected_sido" not in st.session_state:
        st.session_state.selected_sido = None
    if "selected_sigungu" not in st.session_state:
        st.session_state.selected_sigungu = None

    if st.session_state.selected_sido is None:
        if ctprvn:
            try:
                country_map = map_country(ctprvn, employment)
                map_result = st_folium(country_map, width=None, height=560, returned_objects=["last_active_drawing"], key="country_map")
                drawing = map_result.get("last_active_drawing") if isinstance(map_result, dict) else None
                if drawing and drawing.get("properties", {}).get("CTP_KOR_NM"):
                    clicked = drawing["properties"]["CTP_KOR_NM"]
                    if clicked in FOCUS_PROVINCES:
                        st.session_state.selected_sido = clicked
                        st.rerun()
                    elif clicked in EXCLUDED_PROVINCES:
                        st.warning(f"{clicked}: 인기없음 (이번 프로젝트 분석 대상에서 제외된 지역입니다.)")
            except Exception as exc:
                st.warning(f"지도 표시 중 문제가 발생했습니다. 지역 선택으로도 계속 이용할 수 있습니다. ({exc})")
        else:
            st.warning("지도 경계 파일을 인터넷에서 불러오지 못했습니다. 아래 지역 선택으로 이용할 수 있습니다.")
        chosen = st.selectbox("시도 선택 (지도 연결이 안 될 때 사용)", FOCUS_PROVINCES, index=0)
        if st.button("선택한 시도 열기", type="primary"):
            st.session_state.selected_sido = chosen
            st.rerun()
        st.info("지도에서 청록색 지역을 누르면 상세 화면으로 이동합니다. 회색 지역은 '인기없음'으로 표시한 제외 지역입니다.")
        with st.expander("인기없음으로 표시한 지역 보기"):
            st.write(", ".join(EXCLUDED_PROVINCES))
            st.caption("실제 인기도 순위가 아니라 프로젝트 범위를 줄이기 위한 표시입니다.")
    else:
        selected_sido = st.session_state.selected_sido
        top1, top2 = st.columns([4,1])
        with top1:
            st.markdown(f"### 2. {selected_sido} 시군구 상세 지도")
        with top2:
            if st.button("← 전국 지도", use_container_width=True):
                st.session_state.selected_sido = None
                st.session_state.selected_sigungu = None
                st.rerun()

        if sig:
            try:
                province_map, feature_count = map_province(sig, selected_sido, employment)
                st.caption(f"지도에 표시된 경계: {feature_count}개 · 초록색일수록 고용률이 높은 구간(자료 미수록 지역은 회색)")
                result = st_folium(province_map, width=None, height=570, returned_objects=["last_active_drawing"], key=f"province_map_{selected_sido}")
                drawing = result.get("last_active_drawing") if isinstance(result, dict) else None
                if drawing:
                    props = drawing.get("properties", {})
                    clicked_name = props.get("SIG_KOR_NM") or props.get("FULL_NM", "").replace(selected_sido, "").strip()
                    if clicked_name:
                        st.session_state.selected_sigungu = clicked_name
            except Exception as exc:
                st.warning(f"시군구 지도를 표시하지 못했습니다. 아래 지역 목록으로 계속 이용할 수 있습니다. ({exc})")
        else:
            st.warning("시군구 경계 데이터를 불러오지 못했습니다. 지역 목록에서 시군구를 선택할 수 있습니다.")

        all_local = sorted(employment.loc[employment["sido"] == selected_sido, "sigungu"].unique().tolist())
        selected_feature = st.session_state.get("selected_sigungu")
        map_names = []
        if sig:
            for ft in sig.get("features", []):
                pr=ft.get("properties", {})
                if province_matches(selected_sido, pr.get("SIDO_NM", "")):
                    nm=pr.get("SIG_KOR_NM")
                    if nm: map_names.append(nm)
        options=sorted(set(map_names) | set(all_local))
        if options:
            default_idx = options.index(selected_feature) if selected_feature in options else 0
            picked = st.selectbox("시군구 선택 (지도 클릭이 안 될 때도 사용 가능)", options, index=default_idx)
            if st.button("선택 지역 통계 보기", type="primary"):
                st.session_state.selected_sigungu = picked
                st.rerun()
        else:
            st.info("이 시도의 행정구역 목록을 불러오지 못했습니다.")

        if selected_feature:
            row = get_area_row(employment, selected_sido, selected_feature)
            st.divider()
            st.markdown(f"### 📍 {selected_sido} {selected_feature}")
            if row is None:
                st.warning("이 지역의 시군구 통계는 현재 프로젝트 데이터 파일에 없습니다. 공식 보고서에서 확인할 수 있어요. 임의의 값은 표시하지 않습니다.")
            else:
                c1,c2,c3,c4 = st.columns(4)
                with c1: show_metric_card("고용률", f"{row['employment_rate']:.1f}%")
                with c2: show_metric_card("실업률", f"{row['unemployment_rate']:.1f}%")
                with c3: show_metric_card("경제활동참가율", f"{row['participation_rate']:.1f}%")
                with c4: show_metric_card("취업자 수", format_count(row['employed_thousand']))
                c5,c6,c7,c8 = st.columns(4)
                with c5: show_metric_card("실업자 수", format_count(row['unemployed_thousand']))
                with c6: show_metric_card("경제활동인구", format_count(row['economically_active_thousand']))
                with c7: show_metric_card("15세 이상 인구", format_count(row['population_15plus_thousand']))
                with c8: show_metric_card("15~64세 고용률", f"{row['employment_rate_15_64']:.1f}%")
                if bool(row.get("rse_warning", False)):
                    st.warning("원자료에서 별표(*)가 붙은 값이 포함되어 있습니다. 해당 추정값은 상대표준오차가 25% 이상이므로 해석에 주의하세요.")
                with st.expander("통근·근무지 통계 더 보기"):
                    a,b,c=st.columns(3)
                    a.metric("거주지 내 통근 취업자", format_count(row['resident_commuters_thousand']))
                    b.metric("타지역 통근 취업자", format_count(row['outside_commuters_thousand']))
                    c.metric("근무지 기준 취업자", format_count(row['workplace_employed_thousand']))
                st.caption(f"조사 기준: {row['survey_period']} · 발표일: {row['release_date']} · 취업자 수 단위: 천 명")
            wage = get_wage_row(wages, selected_sido)
            if wage is not None:
                st.markdown("#### 해당 시도의 임금 참고 정보")
                w1,w2=st.columns(2)
                w1.metric("시도 4월 임금총액", f"{wage['monthly_gross_wage_won']:,.0f}원")
                w2.metric("단순 연 환산값 (월평균 × 12)", f"{wage['annualized_reference_won']:,.0f}원")
                st.caption("주의: 임금 자료는 시도 단위이며 시군구 실측값이 아닙니다. 연 환산값은 계산 참고치로, 실제 개인 연봉 통계가 아닙니다.")
            else:
                st.info("이 시도의 임금 자료는 자료 없음으로 처리되어 있습니다.")

elif page == "지역별 고용률 비교":
    st.subheader("지역별 고용률 비교")
    focus_employment = employment[employment["sido"].isin(FOCUS_PROVINCES)].copy()
    focus_count = focus_employment[["sido", "sigungu"]].drop_duplicates().shape[0]
    st.caption(f"주요 8개 시도, 시군구 {focus_count}곳만 비교합니다. 나머지 지역은 '인기없음'으로 표시하고 제외했습니다.")
    st.caption("※ 인기없음은 실제 인기도 통계가 아니라 프로젝트 편의를 위한 분류입니다.")
    valid = focus_employment.dropna(subset=["employment_rate"]).copy()
    province_filter = st.selectbox("시도 범위", ["주요 지역 전체"] + FOCUS_PROVINCES)
    if province_filter != "주요 지역 전체":
        valid=valid[valid["sido"]==province_filter]
    if valid.empty:
        st.warning("선택한 범위에 비교할 통계가 없습니다.")
    else:
        metric_choice=st.selectbox("비교 지표", ["고용률", "실업률", "경제활동참가율"])
        metric_col={"고용률":"employment_rate","실업률":"unemployment_rate","경제활동참가율":"participation_rate"}[metric_choice]
        valid=valid.dropna(subset=[metric_col]).sort_values(metric_col, ascending=(metric_choice=="실업률"), kind="stable")
        high, low = st.columns(2)
        with high:
            st.markdown("#### 상위 10개 지역")
            top=valid.sort_values(metric_col,ascending=False).head(10)
            fig=px.bar(top.sort_values(metric_col),x=metric_col,y="sigungu",color=metric_col,orientation="h",labels={metric_col:metric_choice+" (%)","sigungu":"시군구"},title=f"{metric_choice} 상위 10개")
            fig.update_layout(height=440,showlegend=False)
            st.plotly_chart(fig,use_container_width=True)
        with low:
            st.markdown("#### 하위 10개 지역")
            bottom=valid.sort_values(metric_col,ascending=True).head(10)
            fig2=px.bar(bottom.sort_values(metric_col,ascending=True),x=metric_col,y="sigungu",color=metric_col,orientation="h",labels={metric_col:metric_choice+" (%)","sigungu":"시군구"},title=f"{metric_choice} 하위 10개")
            fig2.update_layout(height=440,showlegend=False)
            st.plotly_chart(fig2,use_container_width=True)
        view=valid[["sido","sigungu","employment_rate","unemployment_rate","participation_rate","employed_thousand"]].copy()
        view=view.rename(columns={"sido":"시도","sigungu":"시군구","employment_rate":"고용률(%)","unemployment_rate":"실업률(%)","participation_rate":"경제활동참가율(%)","employed_thousand":"취업자 수(천 명)"})
        st.dataframe(view,hide_index=True,use_container_width=True)
        st.download_button("현재 비교 데이터 CSV 다운로드",view.to_csv(index=False,encoding="utf-8-sig"),file_name="job_insight_comparison.csv",mime="text/csv")

else:
    st.subheader("자료 출처와 해석 시 주의사항")
    st.markdown("""
**고용 통계**
- 기관: 국가데이터처(통계청)
- 조사: 2026년 상반기 지역별고용조사 시군구 주요고용지표
- 기준 시점: 2026년 4월
- 발표일: 2026년 8월 20일
- 원자료: [공식 보도자료 및 통계표 PDF](https://mods.go.kr/board.es?act=view&bid=211&list_no=446550&mid=a10301030300)
- 인구·취업자·실업자 등 인원 단위는 천 명, 비율은 %입니다.

**임금 통계**
- 기관: 고용노동부
- 조사: 사업체노동력조사 지역별 임금 및 근로시간 통계
- 기준 시점: 2026년 4월
- 발표일: 2026년 9월 30일
- [고용노동부 공식 발표](https://moel.go.kr/news/enews/report/enewsView.do?news_seq=20022)
- 임금은 시도 단위로만 표시합니다. 시군구 임금 데이터는 제공하지 않습니다.

**지도 경계**
- 공개 GeoJSON: [kr-admin-geojson](https://github.com/KnellBalm/kr-admin-geojson)
- 원본 행정구역 경계 배포 기준: 2023년 7월 29일, WGS84로 가공된 시도 17개·시군구 250개 피처
- 지도는 시각적 탐색 용도이며 통계 공표 단위(228개)와 지도 피처 수(250개)는 다릅니다.

**중요한 해석 주의사항**
1. 원본 CSV에는 시군구 228곳이 수록되어 있습니다. 다만 사용자의 요청에 따라 서울·부산·인천·대구·대전·광주·울산·경기도 등 8개 시도만 화면에서 분석합니다.
2. 나머지 9개 시도는 화면에서 '인기없음'으로 표시하고 분석에서 제외합니다. 이는 실제 인기도 조사 결과가 아니라 프로젝트 범위 설정을 위한 임의의 표시입니다.
3. 지도 경계는 2023년 자료이고 고용 통계는 2026년 기준입니다. 행정구역 개편으로 이름·경계가 다를 수 있습니다.
4. 원자료의 `*` 표시는 상대표준오차가 25% 이상인 추정값입니다. 이런 값은 해석할 때 주의해야 합니다.
5. 월평균 임금에 12를 곱한 값은 단순 연 환산 참고치이며, 실제 연봉이나 개인 급여를 뜻하지 않습니다.
6. 조사별 조사 대상·산식·기준이 다르므로 고용률과 임금을 하나의 지표처럼 직접 비교하면 안 됩니다.
7. 시군구별 자료가 없을 때 0 또는 임의의 추정값을 넣지 않습니다.
""")
    st.markdown("#### 현재 데이터 확보 현황")
    focus_count = employment[employment["sido"].isin(FOCUS_PROVINCES)][["sido", "sigungu"]].drop_duplicates().shape[0]
    st.metric("원본 시군구 고용 통계", f"{record_count}개 / 228개", "원본 파일 수록 기준")
    st.metric("화면 분석 대상", f"{focus_count}개 시군구 / 8개 시도")
    st.metric("시도 임금 통계", f"{wages['sido'].nunique()}개 / 17개", f"{wages['sido'].nunique()/17*100:.1f}% 확보")
    st.dataframe(wages[["sido","monthly_gross_wage_won","annualized_reference_won","reference_period","release_date"]].rename(columns={"sido":"시도","monthly_gross_wage_won":"4월 임금총액(원)","annualized_reference_won":"단순 연 환산(원)","reference_period":"기준 시점","release_date":"발표일"}),hide_index=True,use_container_width=True)

st.divider()
st.caption("JOB INSIGHT · 학생 프로젝트 · 데이터는 공식 통계표에 근거하며, 미확보 지역은 임의 생성하지 않습니다.")

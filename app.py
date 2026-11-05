from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

import folium
import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from streamlit_folium import st_folium

# ============================================================
# JOB INSIGHT
# 지역별 취업·실업 통계와 시도별 임금·근로시간을 보는 Streamlit 앱
# 고용 CSV는 사용자가 제공한 GitHub Raw 주소에서 읽습니다.
# ============================================================

st.set_page_config(
    page_title="JOB INSIGHT | 지역별 고용 통계",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

BASE_DIR = Path(__file__).resolve().parent

# 이미 GitHub 저장소에 올라가 있는 CSV 원본 주소
EMPLOYMENT_URL = "https://raw.githubusercontent.com/zlboyeol-commits/job-insight/main/employment.csv"
WAGES_URL = "https://raw.githubusercontent.com/zlboyeol-commits/job-insight/main/wages.csv"

# 지도 경계는 공개 GeoJSON을 앱 실행 시 불러옵니다.
PROVINCE_GEO_URL = "https://raw.githubusercontent.com/KnellBalm/kr-admin-geojson/main/ctprvn.geojson"
DISTRICT_GEO_URL = "https://raw.githubusercontent.com/KnellBalm/kr-admin-geojson/main/sig.geojson"

ALL_PROVINCES = [
    "서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시",
    "대전광역시", "울산광역시", "세종특별자치시", "경기도", "강원특별자치도",
    "충청북도", "충청남도", "전북특별자치도", "전라남도", "경상북도",
    "경상남도", "제주특별자치도",
]

# 사용자가 정한 주요 8개 시도만 상세 분석합니다.
FOCUS_PROVINCES = [
    "서울특별시", "부산광역시", "인천광역시", "대구광역시",
    "대전광역시", "광주광역시", "울산광역시", "경기도",
]
EXCLUDED_PROVINCES = [p for p in ALL_PROVINCES if p not in FOCUS_PROVINCES]

PROVINCE_ALIASES = {
    "강원특별자치도": {"강원특별자치도", "강원도"},
    "전북특별자치도": {"전북특별자치도", "전라북도", "전북도"},
    "세종특별자치시": {"세종특별자치시", "세종시"},
}

PROVINCE_CENTERS = {
    "서울특별시": [37.5665, 126.9780],
    "부산광역시": [35.1796, 129.0756],
    "인천광역시": [37.4563, 126.7052],
    "대구광역시": [35.8714, 128.6014],
    "광주광역시": [35.1595, 126.8526],
    "대전광역시": [36.3504, 127.3845],
    "울산광역시": [35.5384, 129.3114],
    "경기도": [37.4138, 127.5183],
}

EMPLOYMENT_REQUIRED = {
    "sido", "sigungu", "population_15plus_thousand",
    "economically_active_thousand", "employed_thousand",
    "unemployed_thousand", "participation_rate", "employment_rate",
    "employment_rate_15_64", "unemployment_rate", "rse_warning",
    "survey_period", "release_date", "source",
}
WAGES_REQUIRED = {
    "sido", "monthly_gross_wage_won", "annualized_reference_won",
    "monthly_work_hours", "reference_period", "release_date",
    "worker_scope", "source", "quality_note",
}


# -------------------------- 자료 불러오기 --------------------------
@st.cache_data(ttl=60 * 60 * 12, show_spinner="공식 통계 CSV를 불러오는 중...")
def read_csv_source(filename: str, raw_url: str) -> pd.DataFrame:
    """먼저 저장소 안의 CSV를 찾고, 없으면 GitHub Raw 주소에서 읽습니다."""
    local_path = BASE_DIR / filename
    if local_path.exists():
        return pd.read_csv(local_path, encoding="utf-8-sig")

    response = requests.get(
        raw_url,
        timeout=25,
        headers={"User-Agent": "JOB-INSIGHT-Streamlit-Student-Project"},
    )
    response.raise_for_status()
    response.encoding = "utf-8"
    from io import StringIO
    return pd.read_csv(StringIO(response.text))


@st.cache_data(ttl=60 * 60 * 24, show_spinner=False)
def read_geojson(url: str) -> dict[str, Any] | None:
    try:
        response = requests.get(url, timeout=20, headers={"User-Agent": "JOB-INSIGHT-Student-Project"})
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict) and isinstance(payload.get("features"), list):
            return payload
    except (requests.RequestException, ValueError):
        return None
    return None


def check_columns(df: pd.DataFrame, required: set[str], filename: str) -> None:
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"{filename}에 필요한 열이 없습니다: {', '.join(missing)}")


def as_number(value: Any) -> float | None:
    try:
        result = float(value)
        return result if pd.notna(result) else None
    except (TypeError, ValueError):
        return None


def is_true(value: Any) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes", "y", "t"}


def normalize_name(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def province_matches(selected: str, geo_name: str) -> bool:
    aliases = PROVINCE_ALIASES.get(selected, {selected})
    normalized_aliases = {normalize_name(item) for item in aliases}
    return normalize_name(geo_name) in normalized_aliases


def clean_popup_text(value: Any) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]*>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_clicked_name(result: Any, candidates: list[str]) -> str | None:
    """지도 클릭 결과(팝업/툴팁)에서 현재 지역명을 찾습니다."""
    if not isinstance(result, dict):
        return None
    texts = [
        clean_popup_text(result.get("last_object_clicked_popup")),
        clean_popup_text(result.get("last_object_clicked_tooltip")),
    ]
    ordered = sorted(set(candidates), key=len, reverse=True)
    for text in texts:
        if not text:
            continue
        for candidate in ordered:
            if candidate and candidate in text:
                return candidate
    return None


def format_people(value: Any) -> str:
    number = as_number(value)
    return "자료 없음" if number is None else f"{number:,.0f}천 명"


def format_rate(value: Any) -> str:
    number = as_number(value)
    return "자료 없음" if number is None else f"{number:.1f}%"


def color_for_employment(rate: Any) -> str:
    number = as_number(rate)
    if number is None:
        return "#d8dee7"
    if number >= 70:
        return "#176b55"
    if number >= 65:
        return "#3c9676"
    if number >= 60:
        return "#8fc7a9"
    if number >= 55:
        return "#f1c879"
    return "#e28b79"


def get_area_row(df: pd.DataFrame, sido: str, sigungu: str) -> pd.Series | None:
    subset = df[
        (df["sido"].astype(str) == sido)
        & (df["sigungu"].map(normalize_name) == normalize_name(sigungu))
    ]
    return None if subset.empty else subset.iloc[0]


def show_area_detail(employment: pd.DataFrame, wages: pd.DataFrame, sido: str, sigungu: str) -> None:
    row = get_area_row(employment, sido, sigungu)
    st.divider()
    st.subheader(f"📍 {sido} {sigungu}")

    if row is None:
        st.warning("이 지역의 고용 통계 행을 CSV에서 찾지 못했습니다. 숫자를 임의로 만들지 않고 '자료 없음'으로 표시합니다.")
    else:
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("고용률 (15세 이상)", format_rate(row.get("employment_rate")))
        k2.metric("실업률", format_rate(row.get("unemployment_rate")))
        k3.metric("경제활동참가율", format_rate(row.get("participation_rate")))
        k4.metric("15~64세 고용률", format_rate(row.get("employment_rate_15_64")))

        k5, k6, k7, k8 = st.columns(4)
        k5.metric("취업자 수", format_people(row.get("employed_thousand")))
        k6.metric("실업자 수", format_people(row.get("unemployed_thousand")))
        k7.metric("경제활동인구", format_people(row.get("economically_active_thousand")))
        k8.metric("15세 이상 인구", format_people(row.get("population_15plus_thousand")))

        if is_true(row.get("rse_warning")):
            st.warning(
                "원자료에서 별표(*)가 붙은 지표가 포함된 지역입니다. "
                "해당 지표의 상대표준오차가 25% 이상일 수 있어 해석에 특히 주의해야 합니다."
            )

        with st.expander("통근·근무지 통계 더 보기"):
            a, b, c, d = st.columns(4)
            a.metric("거주지 내 통근 취업자", format_people(row.get("resident_commuters_thousand")))
            b.metric("타지역 통근 취업자", format_people(row.get("outside_commuters_thousand")))
            c.metric("지역활동인구", format_people(row.get("regional_activity_thousand")))
            d.metric("근무지 기준 취업자", format_people(row.get("workplace_employed_thousand")))
            a2, b2 = st.columns(2)
            a2.metric("비경제활동인구", format_people(row.get("inactive_thousand")))
            b2.metric("경제활동인구", format_people(row.get("economically_active_thousand")))

        st.caption(
            f"조사 기준: {row.get('survey_period', '자료 없음')} · "
            f"발표일: {row.get('release_date', '자료 없음')} · 인원 단위: 천 명"
        )

    wage_rows = wages[wages["sido"].astype(str) == sido]
    st.markdown("#### 해당 시도의 임금 참고 자료")
    if wage_rows.empty:
        st.info("시도별 임금 자료 없음")
    else:
        wage = wage_rows.iloc[0]
        w1, w2, w3 = st.columns(3)
        monthly = as_number(wage.get("monthly_gross_wage_won"))
        annual = as_number(wage.get("annualized_reference_won"))
        hours = as_number(wage.get("monthly_work_hours"))
        w1.metric("4월 임금총액", "자료 없음" if monthly is None else f"{monthly:,.0f}원")
        w2.metric("월액 × 12 참고값", "자료 없음" if annual is None else f"{annual:,.0f}원")
        w3.metric("4월 월 근로시간", "자료 없음" if hours is None else f"{hours:.1f}시간")
        st.caption(
            "임금은 시군구 값이 아니라 시도 단위의 상용근로자 1인당 4월 임금총액입니다. "
            "월액×12는 실제 연봉이 아닌 단순 계산 참고값입니다."
        )


def make_country_map(geo: dict[str, Any]) -> folium.Map:
    fmap = folium.Map(location=[36.3, 127.8], zoom_start=7, tiles="CartoDB positron", control_scale=True)

    def style(feature: dict[str, Any]) -> dict[str, Any]:
        name = feature.get("properties", {}).get("CTP_KOR_NM", "")
        included = any(normalize_name(name) == normalize_name(p) for p in FOCUS_PROVINCES)
        return {
            "fillColor": "#438f88" if included else "#c7cdd4",
            "color": "#ffffff",
            "weight": 1.5,
            "fillOpacity": 0.72,
        }

    popup_fields = ["CTP_KOR_NM"]
    folium.GeoJson(
        geo,
        name="대한민국 17개 시도",
        style_function=style,
        highlight_function=lambda feature: {"weight": 3, "color": "#203b53", "fillOpacity": 0.9},
        tooltip=folium.GeoJsonTooltip(fields=popup_fields, aliases=["시도"], sticky=True),
        popup=folium.GeoJsonPopup(fields=popup_fields, aliases=["클릭한 시도"], labels=True),
    ).add_to(fmap)
    return fmap


def make_district_map(geo: dict[str, Any], sido: str, province_df: pd.DataFrame) -> tuple[folium.Map, int, list[str]]:
    features = []
    names: list[str] = []
    rate_lookup = {
        normalize_name(row["sigungu"]): as_number(row.get("employment_rate"))
        for _, row in province_df.iterrows()
    }

    for feature in geo.get("features", []):
        props = feature.get("properties", {})
        geo_sido = props.get("SIDO_NM", "")
        if province_matches(sido, geo_sido):
            features.append(feature)
            district = props.get("SIG_KOR_NM", "")
            if district:
                names.append(str(district))

    subset = {"type": "FeatureCollection", "features": features}
    center = PROVINCE_CENTERS.get(sido, [36.3, 127.8])
    fmap = folium.Map(location=center, zoom_start=9, tiles="CartoDB positron", control_scale=True)

    def style(feature: dict[str, Any]) -> dict[str, Any]:
        district = normalize_name(feature.get("properties", {}).get("SIG_KOR_NM", ""))
        return {
            "fillColor": color_for_employment(rate_lookup.get(district)),
            "color": "#ffffff",
            "weight": 1.1,
            "fillOpacity": 0.76,
        }

    if features:
        district_layer = folium.GeoJson(
            subset,
            name=f"{sido} 시군구",
            style_function=style,
            highlight_function=lambda feature: {"weight": 3, "color": "#203b53", "fillOpacity": 0.92},
            tooltip=folium.GeoJsonTooltip(fields=["SIG_KOR_NM"], aliases=["시군구"], sticky=True),
            popup=folium.GeoJsonPopup(fields=["SIG_KOR_NM"], aliases=["클릭한 시군구"], labels=True),
        ).add_to(fmap)
        try:
            fmap.fit_bounds(district_layer.get_bounds())
        except Exception:
            pass
    return fmap, len(features), names


# -------------------------- 앱 시작 --------------------------
st.markdown(
    """
    <style>
    .block-container {max-width: 1450px; padding-top: 1.2rem; padding-bottom: 2rem;}
    .hero {padding: 1.25rem 1.5rem; border-radius: 16px; background: linear-gradient(115deg,#10283f,#28636c); color: white; margin-bottom: 1rem;}
    .hero h1 {font-size: 2.1rem; margin: 0; color: white;}
    .hero p {margin: .35rem 0 0 0; color: #e0edf0;}
    .note {background: #fff8e8; border-left: 4px solid #e4a63a; padding: .75rem 1rem; border-radius: 8px;}
    </style>
    <div class="hero">
      <h1>JOB INSIGHT</h1>
      <p>지도로 찾아보는 대한민국 지역별 취업·실업·임금 통계</p>
    </div>
    """,
    unsafe_allow_html=True,
)

try:
    employment = read_csv_source("employment.csv", EMPLOYMENT_URL)
    wages = read_csv_source("wages.csv", WAGES_URL)
    check_columns(employment, EMPLOYMENT_REQUIRED, "employment.csv")
    check_columns(wages, WAGES_REQUIRED, "wages.csv")
except Exception as exc:
    st.error("통계 자료를 불러오지 못했습니다.")
    st.code(str(exc))
    st.info(
        "GitHub 저장소 최상위에 employment.csv와 wages.csv가 있는지 확인하거나, "
        "네트워크 연결 후 다시 실행해 주세요."
    )
    st.stop()

# 숫자 열은 숫자로 바꾸고, 읽을 수 없는 값은 결측값으로 둡니다.
EMPLOYMENT_NUMERIC = [
    "population_15plus_thousand", "economically_active_thousand", "employed_thousand",
    "resident_commuters_thousand", "outside_commuters_thousand", "unemployed_thousand",
    "inactive_thousand", "participation_rate", "employment_rate", "employment_rate_15_64",
    "unemployment_rate", "regional_activity_thousand", "workplace_employed_thousand",
]
WAGE_NUMERIC = [
    "monthly_gross_wage_won", "annualized_reference_won", "monthly_work_hours",
    "scheduled_actual_hours", "overtime_hours",
]
for column in EMPLOYMENT_NUMERIC:
    employment[column] = pd.to_numeric(employment[column], errors="coerce")
for column in WAGE_NUMERIC:
    if column in wages.columns:
        wages[column] = pd.to_numeric(wages[column], errors="coerce")

employment["sido"] = employment["sido"].astype(str).str.strip()
employment["sigungu"] = employment["sigungu"].astype(str).str.strip()
wages["sido"] = wages["sido"].astype(str).str.strip()

focus_employment = employment[employment["sido"].isin(FOCUS_PROVINCES)].copy()
focus_wages = wages[wages["sido"].isin(FOCUS_PROVINCES)].copy()
focus_municipalities = focus_employment[["sido", "sigungu"]].drop_duplicates().shape[0]
source_municipalities = employment[["sido", "sigungu"]].drop_duplicates().shape[0]

with st.sidebar:
    st.markdown("## 메뉴")
    page = st.radio(
        "페이지 선택",
        ["지도에서 지역 찾기", "취업·실업 비교", "시도별 임금 비교", "자료 출처와 한계"],
        label_visibility="collapsed",
    )
    st.divider()
    st.markdown("### 데이터 현황")
    st.metric("원본 고용 통계", f"{source_municipalities}개 시군구")
    st.metric("화면 분석 지역", f"{focus_municipalities}개 시군구")
    st.caption("분석 대상은 주요 8개 시도입니다.")
    st.caption("나머지 9개 시도는 '인기없음(분석 제외)'으로 표시합니다.")
    st.caption("※ 인기없음은 실제 인기도 조사 결과가 아닙니다.")

st.markdown(
    "<div class='note'><b>자료 해석 주의:</b> 통계는 표본조사 추정값이며 전사·반올림 오차가 있을 수 있습니다. "
    "화면의 값은 참고용이며 정확한 수치가 필요하면 공식 원문을 확인하세요.</div>",
    unsafe_allow_html=True,
)

# -------------------------- 페이지 1: 지도 --------------------------
if page == "지도에서 지역 찾기":
    st.subheader("대한민국 지도에서 지역 선택")
    st.caption("청록색 시도를 선택하면 시군구 지도로 확대됩니다. 회색 지역은 이번 프로젝트에서 제외한 지역입니다.")

    st.session_state.setdefault("selected_sido", None)
    st.session_state.setdefault("selected_sigungu", None)
    st.session_state.setdefault("excluded_clicked", None)

    province_geo = read_geojson(PROVINCE_GEO_URL)
    district_geo = read_geojson(DISTRICT_GEO_URL)

    if st.session_state.selected_sido is None:
        if province_geo:
            country_map = make_country_map(province_geo)
            map_result = st_folium(
                country_map,
                width=None,
                height=560,
                returned_objects=["last_object_clicked_popup", "last_object_clicked_tooltip"],
                key="job_insight_country_map_v2",
            )
            clicked = extract_clicked_name(map_result, ALL_PROVINCES)
            if clicked:
                if clicked in FOCUS_PROVINCES:
                    st.session_state.selected_sido = clicked
                    st.session_state.selected_sigungu = None
                    st.session_state.excluded_clicked = None
                    st.rerun()
                else:
                    st.session_state.excluded_clicked = clicked
                    st.rerun()
        else:
            st.warning("시도 지도 경계 데이터를 불러오지 못했습니다. 아래 지역 선택으로 이용할 수 있습니다.")

        if st.session_state.excluded_clicked:
            st.warning(f"{st.session_state.excluded_clicked}: 인기없음 — 이번 프로젝트의 상세 분석에서 제외한 지역입니다.")

        st.markdown("#### 지도 클릭이 되지 않을 때")
        fallback_sido = st.selectbox("분석할 시도 선택", FOCUS_PROVINCES, key="fallback_sido")
        if st.button("선택한 시도 열기", type="primary"):
            st.session_state.selected_sido = fallback_sido
            st.session_state.selected_sigungu = None
            st.session_state.excluded_clicked = None
            st.rerun()
        with st.expander("인기없음으로 표시한 지역"):
            st.write(" · ".join(EXCLUDED_PROVINCES))
            st.caption("실제 인기도 조사 결과가 아니라 사용자가 정한 프로젝트 제외 지역입니다.")

    else:
        selected_sido = st.session_state.selected_sido
        title_col, button_col = st.columns([5, 1])
        title_col.markdown(f"### {selected_sido} 시군구 지도")
        if button_col.button("← 전국 지도", use_container_width=True):
            st.session_state.selected_sido = None
            st.session_state.selected_sigungu = None
            st.rerun()

        province_df = focus_employment[focus_employment["sido"] == selected_sido].copy()
        district_names: list[str] = []
        if district_geo:
            district_map, feature_count, district_names = make_district_map(district_geo, selected_sido, province_df)
            st.caption(f"지도 경계 {feature_count}개 · 고용률이 높은 구간은 녹색 계열로 표시")
            result = st_folium(
                district_map,
                width=None,
                height=560,
                returned_objects=["last_object_clicked_popup", "last_object_clicked_tooltip"],
                key=f"job_insight_district_map_{normalize_name(selected_sido)}_v2",
            )
            candidate_names = list(set(district_names + province_df["sigungu"].astype(str).tolist()))
            clicked_district = extract_clicked_name(result, candidate_names)
            if clicked_district:
                st.session_state.selected_sigungu = clicked_district
                st.rerun()
        else:
            st.warning("시군구 지도 경계 데이터를 불러오지 못했습니다. 아래 목록으로 선택할 수 있습니다.")

        options = sorted(set(district_names + province_df["sigungu"].astype(str).tolist()))
        if options:
            current = st.session_state.selected_sigungu
            default_index = options.index(current) if current in options else 0
            pick_col, action_col = st.columns([4, 1])
            with pick_col:
                picked_district = st.selectbox("시군구 직접 선택", options, index=default_index, key=f"district_fallback_{normalize_name(selected_sido)}")
            with action_col:
                st.write("")
                st.write("")
                if st.button("통계 보기", type="primary"):
                    st.session_state.selected_sigungu = picked_district
                    st.rerun()

        if st.session_state.selected_sigungu:
            show_area_detail(employment, wages, selected_sido, st.session_state.selected_sigungu)

# -------------------------- 페이지 2: 고용 비교 --------------------------
elif page == "취업·실업 비교":
    st.subheader("주요 지역 취업·실업 통계 비교")
    st.caption(f"주요 8개 시도, 시군구 {focus_municipalities}곳을 대상으로 비교합니다.")

    province_filter = st.selectbox("지역 범위", ["주요 8개 시도 전체"] + FOCUS_PROVINCES)
    view = focus_employment.copy()
    if province_filter != "주요 8개 시도 전체":
        view = view[view["sido"] == province_filter]

    metric_label = st.selectbox("비교할 지표", ["고용률", "실업률", "경제활동참가율", "15~64세 고용률"])
    metric_map = {
        "고용률": "employment_rate",
        "실업률": "unemployment_rate",
        "경제활동참가율": "participation_rate",
        "15~64세 고용률": "employment_rate_15_64",
    }
    metric_col = metric_map[metric_label]
    view = view.dropna(subset=[metric_col]).copy()
    if view.empty:
        st.warning("선택한 지역에 표시할 데이터가 없습니다.")
    else:
        highest = view.sort_values(metric_col, ascending=False).head(10).copy()
        lowest = view.sort_values(metric_col, ascending=True).head(10).copy()
        left, right = st.columns(2)
        with left:
            st.markdown(f"#### {metric_label} 상위 10곳")
            fig_top = px.bar(
                highest.sort_values(metric_col), x=metric_col, y="sigungu", color=metric_col,
                orientation="h", labels={metric_col: f"{metric_label} (%)", "sigungu": "시군구"},
                hover_data=["sido"],
            )
            fig_top.update_layout(height=470, showlegend=False, yaxis_title="시군구")
            st.plotly_chart(fig_top, use_container_width=True)
        with right:
            st.markdown(f"#### {metric_label} 하위 10곳")
            fig_bottom = px.bar(
                lowest.sort_values(metric_col), x=metric_col, y="sigungu", color=metric_col,
                orientation="h", labels={metric_col: f"{metric_label} (%)", "sigungu": "시군구"},
                hover_data=["sido"],
            )
            fig_bottom.update_layout(height=470, showlegend=False, yaxis_title="시군구")
            st.plotly_chart(fig_bottom, use_container_width=True)

        display = view[[
            "sido", "sigungu", "employment_rate", "unemployment_rate", "participation_rate",
            "employment_rate_15_64", "employed_thousand", "unemployed_thousand", "rse_warning",
        ]].copy()
        display = display.rename(columns={
            "sido": "시도", "sigungu": "시군구", "employment_rate": "고용률(%)",
            "unemployment_rate": "실업률(%)", "participation_rate": "경제활동참가율(%)",
            "employment_rate_15_64": "15~64세 고용률(%)", "employed_thousand": "취업자 수(천 명)",
            "unemployed_thousand": "실업자 수(천 명)", "rse_warning": "오차 주의 표시",
        })
        st.dataframe(display, hide_index=True, use_container_width=True)
        st.download_button(
            "현재 비교 데이터 CSV 다운로드",
            data=display.to_csv(index=False, encoding="utf-8-sig"),
            file_name="job_insight_employment_comparison.csv",
            mime="text/csv",
        )

# -------------------------- 페이지 3: 임금 비교 --------------------------
elif page == "시도별 임금 비교":
    st.subheader("시도별 임금·근로시간 비교")
    st.caption("시도 단위 자료입니다. 시군구별 임금 수치로 해석하면 안 됩니다.")
    view = focus_wages.copy()
    if view.empty:
        st.warning("주요 8개 시도의 임금 자료를 찾지 못했습니다.")
    else:
        view = view.sort_values("monthly_gross_wage_won", ascending=False)
        fig = px.bar(
            view, x="sido", y="monthly_gross_wage_won", color="monthly_gross_wage_won",
            labels={"sido": "시도", "monthly_gross_wage_won": "4월 임금총액 (원)"},
            hover_data=["monthly_work_hours", "annualized_reference_won"],
        )
        fig.update_layout(height=450, xaxis_title="시도", yaxis_title="4월 임금총액 (원)")
        st.plotly_chart(fig, use_container_width=True)
        display = view[[
            "sido", "monthly_gross_wage_won", "annualized_reference_won", "monthly_work_hours",
            "scheduled_actual_hours", "overtime_hours", "reference_period", "release_date",
        ]].rename(columns={
            "sido": "시도", "monthly_gross_wage_won": "4월 임금총액(원)",
            "annualized_reference_won": "월액×12 참고 환산(원)", "monthly_work_hours": "월 근로시간",
            "scheduled_actual_hours": "소정실근로시간", "overtime_hours": "초과근로시간",
            "reference_period": "기준 시점", "release_date": "발표일",
        })
        st.dataframe(display, hide_index=True, use_container_width=True)
        st.download_button(
            "임금 비교 데이터 CSV 다운로드",
            data=display.to_csv(index=False, encoding="utf-8-sig"),
            file_name="job_insight_wage_comparison.csv",
            mime="text/csv",
        )
        st.warning(
            "4월 임금총액에는 특별급여가 포함될 수 있습니다. 월액×12 값은 단순 참고 계산이며 "
            "실제 연봉·세후 월급·개인별 급여를 뜻하지 않습니다."
        )

# -------------------------- 페이지 4: 출처와 한계 --------------------------
else:
    st.subheader("자료 출처와 데이터 해석 주의사항")
    st.markdown(
        """
        **고용 통계**
        - 기관: 국가데이터처
        - 자료: 2026년 상반기 지역별고용조사 시군구 주요고용지표
        - 조사 기준: 2026년 4월
        - 발표일: 2026년 8월 20일
        - [사용 중인 원본 CSV 열기](https://raw.githubusercontent.com/zlboyeol-commits/job-insight/main/employment.csv)
        - [국가데이터처 공식 보도자료 및 통계표](https://mods.go.kr/board.es?act=view&bid=211&list_no=446550&mid=a10301030300)

        **임금·근로시간 통계**
        - 기관: 고용노동부
        - 자료: 2026년 4월 시도별 임금·근로시간조사 결과
        - 발표일: 2026년 9월 30일
        - [사용 중인 임금 CSV 열기](https://raw.githubusercontent.com/zlboyeol-commits/job-insight/main/wages.csv)
        - [고용노동부 통계 자료](https://laborstat.moel.go.kr/lsm/bbs/selectBbsDetail.do?bbsId=LSS106&bbsSn=1322)

        **지도 경계**
        - [공개 행정구역 GeoJSON 저장소](https://github.com/KnellBalm/kr-admin-geojson)
        - 지도 경계는 2023년 배포 자료이며 2026년 통계 기준과 다릅니다.
        """
    )

    st.markdown("#### 프로젝트 분석 범위")
    st.write("주요 분석 지역: " + " · ".join(FOCUS_PROVINCES))
    st.write("인기없음(프로젝트 제외): " + " · ".join(EXCLUDED_PROVINCES))
    st.caption("'인기없음'은 실제 지역 인기도 조사 결과가 아니라 화면 분석 범위를 줄이기 위해 사용자가 정한 표시입니다.")

    st.markdown("#### 데이터 확보 현황")
    a, b, c = st.columns(3)
    a.metric("원본 CSV 시군구 행", f"{source_municipalities} / 228")
    b.metric("주요 지역 시군구 행", f"{focus_municipalities}곳")
    c.metric("주요 지역 임금 시도", f"{focus_wages['sido'].nunique()} / 8")

    st.markdown("#### 꼭 알아둘 한계")
    st.markdown(
        """
        1. 고용률·실업률은 표본조사 추정값이므로 표본오차가 있습니다.
        2. `rse_warning=True`인 행은 원자료에서 별표가 붙은 지표가 하나 이상 있다는 뜻입니다. 해당 지표의 상대표준오차가 25% 이상일 수 있습니다.
        3. CSV는 공식 보고서 표를 옮긴 정리 자료이므로 입력·전사 과정에서 오차가 남아 있을 수 있습니다.
        4. 인원 단위는 천 명이며, 반올림 때문에 세부 항목 합계가 맞지 않을 수 있습니다.
        5. 임금은 상용근로자 중심의 시도 단위 4월 임금총액이며 시군구별 임금 자료가 아닙니다.
        6. 월 임금총액×12는 실제 연봉이 아닌 단순 환산 참고값입니다.
        7. 조사별 대상과 산식이 다를 수 있으므로 고용 지표와 임금 지표를 완전히 같은 기준으로 비교하면 안 됩니다.
        8. 지도 경계와 통계 기준 시점이 달라 지역명·경계가 일치하지 않을 수 있습니다.
        """
    )

st.divider()
st.caption("JOB INSIGHT · 학생 프로젝트 · 통계는 참고용이며, 중요한 판단에는 반드시 공식 원문을 확인하세요.")

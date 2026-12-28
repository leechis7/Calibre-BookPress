# Bookpress

Bookpress는 PDF·EPUB·AZW3를 컴퓨터 안에서 압축하는 **독립 데스크톱 앱과 Calibre 플러그인**입니다. 두 버전 모두 같은 압축 엔진을 사용하며, 파일은 외부로 전송하지 않습니다. AZW3는 0.3.0부터 지원합니다.

- **독립 앱** (Windows·Linux·macOS) — PDF·EPUB·AZW3 여러 권을 끌어다 놓고 한 번에 압축할 수 있습니다. 패키지 실행에 Calibre 설치가 필요 없습니다. [독립 앱 사용 방법](#독립-앱-사용-방법)
- **Calibre 플러그인** (Calibre 8 이상) — 서재에서 선택한 책을 압축해 폴더에 사본을 저장하거나, 원본을 백업한 뒤 서재 파일을 바로 교체할 수 있습니다. 상단 도구 모음과 책의 우클릭 메뉴에서 실행합니다. [Calibre 설치 및 사용](#calibre-플러그인-설치-및-사용)

Windows·Linux·macOS 독립 앱과 Calibre 설치용 ZIP은 [GitHub Releases](https://github.com/leechis7/Calibre-BookPress/releases)에서 받을 수 있습니다. Bookpress 소스는 [AGPL-3.0](LICENSE)이며, 배포 파일에 포함된 라이브러리의 라이선스와 소스는 [제3자 소프트웨어 안내](THIRD_PARTY_NOTICES.md)를 참고하세요.

## 독립 앱 사용 방법

1. [GitHub Releases](https://github.com/leechis7/Calibre-BookPress/releases)에서 운영체제에 맞는 파일을 내려받아 실행합니다. Linux에서 소스로 실행할 때는 프로젝트 폴더의 `./run.sh`를 사용합니다.
2. 파일을 창에 끌어다 놓거나 **파일 선택**을 누릅니다. PDF·EPUB·AZW3를 섞어 여러 권 선택할 수 있습니다.
3. 압축 방식과 저장 위치를 확인하고 **압축 시작**을 누릅니다. 처음 열면 **전자책 고압축**이 선택됩니다. PDF·EPUB은 손실 압축하고 AZW3는 권장 압축을 적용합니다.
4. 완료된 행을 두 번 클릭하면 결과 파일이 열립니다. 오류 설명은 상태 칸에 마우스를 올려 확인합니다.

창 제목에서 버전을 확인하고, 오른쪽 위 **도움말**에서 **Bookpress 정보**와 **개정 이력**을 열 수 있습니다.

오른쪽 위 **설정**에서 기본 압축 방식, 최소 절감률과 저장 위치를 저장하면 다음 실행부터 선택됩니다. 메인 화면에서 압축 방식이나 폴더를 바꾸면 그 실행에 적용됩니다.

기본 저장 위치는 각 원본 폴더입니다. 예를 들어 `여행.epub`은 `여행_ebook.epub`으로 저장됩니다. 독립 앱의 **최소 절감률**은 기본 **10%**입니다. 설정값을 초과해 줄어든 압축본만 저장합니다. **0%**로 설정하면 용량이 조금이라도 줄어든 압축본을 모두 저장합니다.

**폴더 변경**으로 저장 폴더를 지정하면 압축본과 함께 압축되지 않은 파일의 원본 사본도 저장합니다. 예를 들어 `여행_원본유지-절감률기준이하.epub`이나 `보고서_압축실패-암호화.pdf`처럼 확장자 앞에 짧은 사유를 붙입니다. 이름이 겹치면 ` (2)`부터 번호를 붙입니다. 일괄 작업을 중지하면 현재 파일까지 처리합니다.

## Calibre 플러그인 설치 및 사용

[최신 릴리스에서 Calibre 플러그인 ZIP 다운로드](https://github.com/leechis7/Calibre-BookPress/releases/latest)

Calibre 8 이상에서 **환경설정 → 플러그인 → 파일에서 플러그인 불러오기**를 열고, 받은 ZIP을 그대로 선택합니다. Calibre를 재시작하면 상단 도구 모음과 서재 책의 우클릭 메뉴에 **Bookpress로 압축**이 추가됩니다. 이후 표시 위치는 **환경설정 → 도구 모음 및 메뉴**에서 바꿀 수 있습니다.

도구 모음에서 **Bookpress로 압축** 옆의 화살표를 눌러 **Bookpress 정보**와 **개정 이력**을 엽니다. 두 화면은 인터넷 연결 없이 볼 수 있습니다.

도구 모음의 **Bookpress로 압축** 옆 화살표에서 **설정**을 열어 압축 방식, 최소 절감률, CPU 우선순위, 저장 방법과 폴더를 저장합니다. 처음 실행할 때 필요한 폴더가 비어 있으면 설정이 열립니다. 이후에는 서재에서 책을 고르고 **Bookpress로 압축**을 눌러 저장된 설정을 한 화면에서 확인한 뒤 시작합니다. 확인 화면의 **설정 변경**으로 기존 설정을 수정할 수 있습니다. 한 책에 지원 형식이 여러 개 있으면 모두 처리합니다.

- **폴더에 사본 저장**은 지정한 폴더에 압축 사본을 저장합니다.
- **서재 파일 교체 (원본 백업)**는 `ORIGINAL_PDF`, `ORIGINAL_EPUB`, `ORIGINAL_AZW3` 중 해당 형식의 백업을 서재에 만들고 검증한 뒤 교체합니다. 이미 다른 버전의 Calibre 백업이 있으면 해당 백업을 유지하고 교체 직전 파일은 책 폴더의 `data/Bookpress`에 보관합니다.
- **서재 파일 교체 (원본을 다른 폴더에 저장)**가 기본 선택입니다. 지정한 폴더에 `책 제목 [서재 번호]_원본.azw3`처럼 원본 사본을 저장하고 검증한 뒤 서재의 같은 형식을 교체합니다. 이름이 겹치면 번호를 붙여 이전 백업을 보존합니다. 결과 상세에서 백업 경로를 확인할 수 있습니다.

**최소 절감률**의 기본값은 **10%**이며, 두 서재 교체 방식에 적용됩니다. 압축 결과가 설정값 이하로 줄어든 파일은 원본을 유지하며, 결과 상세에서 실제 절감률을 확인할 수 있습니다. **0%**로 설정하면 용량이 줄어든 파일을 모두 교체할 수 있습니다. 폴더에 압축 사본을 저장할 때는 용량이 줄어든 파일을 모두 저장합니다.

서재 안에 만든 백업은 Calibre 책 상세의 형식 목록에서 해당 `ORIGINAL_` 항목을 우클릭해 **복원**합니다. 복원 후에는 Calibre가 해당 항목을 제거합니다. 별도 폴더나 `data/Bookpress`에 저장한 원본은 Calibre의 **메타데이터 편집**에서 같은 책에 원래 형식으로 추가해 복원할 수 있습니다. 서재 안에 백업하면 백업 파일도 서재 용량에 포함됩니다.

플러그인은 독립 앱과 같은 압축 엔진을 사용하며, Calibre의 별도 작업 프로세스에서 한 파일씩 압축합니다. **CPU 우선순위**는 **낮음**이 기본값입니다. CPU가 부족하면 다른 프로그램에 우선권을 주고, 한가하면 가용 CPU를 사용합니다. **보통**을 선택하면 일반 프로그램과 같은 우선순위에서 실행합니다.

첫 PDF 압축 때 ZIP에 포함된 운영체제별 PyMuPDF를 Calibre 캐시에 풉니다. ZIP에는 Windows x64, Linux x64·ARM64, macOS Intel·Apple Silicon용 휠과 라이선스 사본이 들어 있습니다. [PyMuPDF 라이선스 및 소스](https://pypi.org/project/PyMuPDF/1.27.2.3/)

## 압축 기준

독립 앱, 명령행과 Calibre 플러그인의 기본 방식은 **전자책 고압축**입니다. PDF와 EPUB은 JPEG 품질 76을 사용하며 EPUB은 그림의 픽셀 크기를 유지합니다. AZW3에는 권장 압축을 적용합니다. 독립 앱이나 플러그인에서 이전에 저장한 압축 방식은 그대로 유지됩니다.

| 방식 | 명령행 옵션 | PDF 이미지 목표 | AZW3 이미지 긴 변 | JPEG 품질 설정 |
|---|---|---:|---:|---:|
| 무손실 압축 | lossless | 원본 유지 | 원본 유지 | 원본 유지 |
| 낮은 압축 | light | 240 dpi | 3,200 px | 92 |
| 권장 압축 | recommended | 160 dpi | 2,048 px | 82 |
| 최대 압축 | extreme | 96 dpi | 1,280 px | 58 |
| **전자책 고압축 (기본 · 손실)** | **ebook** | 120 dpi | 2,048 px | PDF·EPUB 76, AZW3 82 |

Bookpress의 자체 설정값입니다. JPEG 품질은 인코더에 전달하는 값이며 용량 감소율이나 화질 보존율은 파일마다 달라집니다. 설정은 `bookpress/profiles.py`에서 조정할 수 있습니다.

- **PDF**에서 무손실 모드는 중복 객체를 정리하고 데이터와 글꼴을 압축합니다. 낮은·권장·최대 압축에서는 컬러와 회색조 이미지도 처리합니다. 1비트 흑백 스캔은 이미지 재압축에서 제외합니다. 저장 전에 페이지 크기와 방향, 본문, 벡터, 목차, 링크, 주석, 이미지 배치와 렌더링을 원본과 비교합니다. 검증에 실패한 손실 압축 결과는 무손실로 다시 압축합니다. 무손실 결과도 확인할 수 없거나 양식·레이어·첨부 파일 등 검증하기 어려운 기능이 감지된 PDF는 원본을 유지합니다.
- **전자책 고압축**은 PDF의 본문과 캡션을 유지하면서 일부 8비트 이미지를 JPEG로 저장합니다. 그림의 화질이나 색상이 달라질 수 있습니다.
  - **v0.9.0**부터 독립 앱과 Calibre 플러그인은 4채널 ICC 프로필을 읽을 수 있는 CMYK 그림을 화면용 sRGB로 변환합니다. 이 동작은 문서의 인쇄용 출력 프로필 제거 설정과 별개입니다. 손상된 프로필이나 해석할 수 없는 색상 공간은 건너뜁니다.
  - 그림과 같은 크기의 8비트 투명도 마스크(SMask)는 그림과 같은 비율로 축소하고 무손실로 저장합니다. 여러 그림이 공유하는 마스크, 배경색 보정(Matte)이 있는 마스크, 크기가 맞지 않는 마스크는 그림과 함께 유지합니다.
  - 기본적으로 벡터를 유지하며, 페이지의 그리기 명령을 재압축하거나 내용이 같은 명령 스트림을 재사용합니다. 독립 앱과 Calibre 플러그인에서 **설정 → PDF 전자책 고압축 → 복잡한 벡터 그림을 이미지로 변환**을 켜면 분리 가능한 그림만 **288 dpi, JPEG 품질 85, 4:4:4**로 변환하고 투명도는 무손실 마스크로 저장합니다. 기본값은 꺼짐입니다. 처리 시간이 늘고 높은 배율에서 선이 흐려질 수 있습니다. 텍스트, 단순 선 그래프, 분리하기 어려운 그림은 변환 대상에서 제외합니다.
  - 독립 앱과 Calibre 플러그인의 **설정 → PDF 전자책 고압축 → 인쇄용 색상 프로필 제거**는 기본으로 켜져 있습니다. 화면과 인쇄 색상이 달라질 수 있으므로 인쇄용 사본에는 이 옵션을 끄세요. 명령행에서는 `--no-remove-print-profile`로 끌 수 있습니다. 다른 압축 방식에는 적용되지 않습니다.
  - 단일 CMYK 인쇄용 출력 프로필만 제거 대상으로 삼습니다. 다른 객체가 공유하는 프로필은 유지합니다. 제거본이 검증을 통과하지 못하면 원본에서 프로필을 유지해 다시 압축하고 전수 검증합니다. 저장한 압축본의 처리 결과는 독립 앱의 상태 칸에 마우스를 올리거나 Calibre 결과 상세에서 확인할 수 있습니다.
  - 여러 쪽으로 된 PDF에서 첫 쪽의 그림이 지면 절반 이상을 덮고 글자가 400자 이하이면 표지로 판단합니다. 이때 일부 영역의 색상 차이는 조금 더 허용합니다. 밝기 차이와 페이지 전체의 평균 색상 차이, 본문 검증 기준은 그대로 유지합니다.
  - 기존 PDF 검사에 더해 모든 페이지의 추출 텍스트, 순서와 고해상도 렌더링(최대 144 dpi, 긴 변 2,400 px)을 비교합니다. 빈 양식, 레이어와 열기 동작을 확인하며, 태그가 있는 PDF는 구조 트리와 페이지의 태그 연결도 대조합니다.
  - 구조·본문·링크 검사를 통과했지만 화면 차이가 큰 경우 원인 그림과 마스크를 원본으로 되돌려 검사합니다. 벡터 변환은 해당 쪽 단위로 취소합니다. 원인 확인은 최대 96회, 120초로 제한하며, 원본에서 압축본을 다시 만들어 모든 쪽을 재검증합니다. 검증을 통과한 최종 크기에 기존 최소 절감률과 백업 정책을 적용합니다.
  - 실제 양식 필드가 있거나 기능을 검증하기 어려운 PDF는 건너뜁니다. 엔진 중단, 30분 시간 초과 또는 검증 실패 시 교체하지 않습니다. Calibre에서 교체할 때는 백업 검증 후 같은 파일시스템에서 PDF를 원자적으로 교체하고 저장본의 SHA-256과 크기를 다시 확인합니다.
- **EPUB**은 이미지의 픽셀 크기를 유지합니다. 무손실 모드는 각 항목의 원래 내용을 그대로 두고 ZIP을 다시 압축합니다. 손실 압축에서는 **PNG를 JPEG로 변환**이 기본으로 켜져 있습니다. 용량이 줄어드는 불투명 PNG를 변환하고 패키지의 파일명과 미디어 유형, 본문·SVG·CSS의 이미지 링크도 함께 갱신합니다. 압축본을 다시 열어 ZIP의 무결성, 변경된 이미지, 내부 링크를 확인합니다. 안전하게 링크를 갱신하기 어려운 책이나 검증에 실패한 결과는 원래 내부 파일 그대로 ZIP만 다시 압축합니다. 독립 앱과 Calibre 플러그인의 **설정 → EPUB 이미지**에서 JPEG 변환을 끌 수 있습니다. 명령행에서는 `--no-epub-png-to-jpeg`를 사용합니다.
- **AZW3**는 DRM이 없는 단독 KF8 파일을 지원합니다. JPEG·PNG 본문 이미지와 레코드 위치만 갱신해 본문, 목차, 내장 글꼴과 메타데이터를 보존합니다. 책에 표지·썸네일로 표시된 이미지는 그대로 복사하며, 고정 레이아웃으로 표시된 책은 이미지 픽셀 크기를 유지합니다. 무손실 모드는 원본 유지로 처리합니다.
- 암호화·전자 서명이 감지된 PDF와 DRM·전자 서명이 감지된 EPUB은 건너뜁니다. 표준 글꼴 난독화가 적용된 EPUB은 해당 글꼴을 그대로 복사합니다.

## 다른 컴퓨터에서 설치

Python 3.11 이상과 PyMuPDF, Pillow, PyQt6를 사용합니다. 이 프로젝트를 내려받은 뒤 압축을 풀고 프로젝트 폴더에서 실행합니다.

**Linux 또는 macOS**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m bookpress
```

**Windows PowerShell**

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m bookpress
```

Linux 실행 스크립트는 프로젝트의 가상 환경, 기본 Python, mise의 Python 순서로 압축 엔진을 찾습니다. PyQt6를 직접 설치하지 않은 경우 사용 가능한 Calibre의 Qt 환경을 활용합니다.

## 독립 앱과 Calibre 플러그인 빌드

### GitHub Actions

**Actions → Build Bookpress Artifacts → Run workflow**를 실행하면 두 빌드가 각각 검증을 거쳐 실행 결과의 **Artifacts**에 올라옵니다.
Calibre 설치용 ZIP만 필요하면 **Build only the Calibre plugin**을 선택합니다.

| 아티팩트 | 사용 방법 | 지원 형식 |
|---|---|---|
| `Bookpress-Standalone-vX.Y.Z` | 운영체제에 맞는 Windows x64, Linux x64, macOS Apple Silicon 또는 macOS Intel 패키지를 풀어서 실행 | PDF, EPUB, AZW3 |
| `Bookpress-Calibre-vX.Y.Z` | 다운로드한 아티팩트를 풀고 그 안의 `Bookpress-Calibre-vX.Y.Z.zip`을 Calibre에 설치 | PDF, EPUB, AZW3 |

두 빌드 모두 `bookpress/__init__.py`의 버전을 파일명에 사용합니다. 독립 앱에는 플랫폼별 SHA-256 확인 파일이 포함됩니다. `vX.Y.Z` 태그로 빌드할 때는 소스의 버전과 태그를 일치시킵니다. 테스트 빌드의 Actions 결과는 최대 30일 보관합니다. 정식 릴리스를 공개하고 다운로드를 검증한 뒤 해당 빌드의 Actions 아티팩트를 삭제합니다.

- **Windows**는 `Bookpress.exe`를 엽니다.
- **Linux**는 `Bookpress-Linux-x64-vX.Y.Z.tar.gz`를 풀고 `./Bookpress`를 실행합니다. 프로그램 메뉴와 작업표시줄에서 Bookpress 아이콘을 사용하려면 압축을 푼 폴더에서 `./Bookpress --install-desktop`을 한 번 실행합니다. 실행 파일을 옮긴 후에는 새 위치에서 다시 등록합니다. Ubuntu 24.04 기반 데스크톱 환경에서 빌드하며 Qt용 시스템 라이브러리가 필요합니다.
- **macOS**는 CPU에 맞는 묶음을 풀고 `Bookpress.app`을 엽니다. 빌드에는 Apple 공증이 포함되지 않습니다.

### Calibre 플러그인 직접 빌드

개발용 ZIP은 pip가 있는 Python에서 `python3 scripts/build_calibre_plugin.py`로 만듭니다. 처음 빌드에는 PyPI에서 플랫폼별 휠을 받을 인터넷 연결이 필요합니다. 출력은 `dist/Bookpress-Calibre-vX.Y.Z.zip`입니다.

### Linux 또는 macOS에서 독립 앱 빌드

```sh
python3 -m venv .venv-build
.venv-build/bin/python -m pip install -r requirements-build.txt
.venv-build/bin/python scripts/build_app.py
```

실행 파일은 Linux에서 `dist/Bookpress`, macOS에서 `dist/Bookpress.app`에 생성됩니다. 버전과 아키텍처가 붙은 배포용 압축 파일과 SHA-256 확인 파일은 `dist/release/`에 생성됩니다.

### Windows PC에서 직접 빌드

빌드할 Windows PC에 **64비트 x64 Python 3.11 이상**을 설치하고 프로젝트 폴더의
`build-windows.cmd`를 두 번 클릭합니다. 처음 빌드할 때는 패키지를 내려받기 위한
인터넷 연결이 필요합니다. 별도의 `.venv-build` 환경에서 테스트, 패키징, 실행 파일
검증을 차례로 수행하며 성공하면 `dist\Bookpress.exe`와 `dist\release\Bookpress-Windows-x64-vX.Y.Z.zip`이 생성됩니다.

생성된 `Bookpress.exe` 한 파일을 Windows PC로 복사해 실행할 수 있습니다.
사용하는 PC에는 Python이나 Calibre를 설치할 필요가 없습니다. 더블클릭하면
프로그램 창이 열리며, 처음 실행할 때 내장 파일을 임시 폴더에 풀면서 잠시 걸릴 수 있습니다.
시작 순간 콘솔 창이 잠깐 보일 수 있습니다.

PowerShell에서 빌드하려면:

```powershell
py -3 -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv-build\Scripts\python.exe scripts\build_windows.py
```

빌드 검증은 PDF·EPUB·AZW3의 네 가지 공통 압축 방식과 PDF·EPUB 전자책 고압축, 한글과 공백이 있는 경로, 원본 보존,
오류 후 다음 파일 처리, GUI와 EXE 압축 작업 간 진행률·결과 전달을 확인합니다.
실제 Windows 화면의 표시 상태는 생성된 EXE를 열어 확인하세요.

PyInstaller는 대상 운영체제에서 빌드해야 하므로 이 Windows 빌드는 Windows에서 실행합니다.
압축 작업의 표준 출력을 유지하기 위해 `--windowed` 대신 콘솔 자동 숨김을 사용합니다.
참고: [PyInstaller 빌드 환경](https://www.pyinstaller.org/en/stable/),
[콘솔 숨김 옵션](https://www.pyinstaller.org/en/stable/usage.html#cmdoption-hide-console).

## 명령행

```sh
./run.sh "소설.epub" "연구 자료.pdf" "킨들 책.azw3"
./run.sh --mode lossless --output-dir ./압축본 "원본.pdf"
./run.sh -m ebook --minimum-savings 10 -o ./압축본 "그림 많은 책.pdf"
./run.sh -m ebook --rasterize-vectors -o ./압축본 "복잡한 도면.pdf"
./run.sh -m extreme -o ./압축본 "화보.epub"
```

가상 환경에서 `python -m bookpress` 뒤에 같은 옵션을 붙일 수 있습니다. `-o`를 지정하면 압축되지 않은 파일의 원본 사본도 사유를 붙여 같은 폴더에 저장합니다. 하나라도 오류가 발생하면 나머지 파일을 처리한 뒤 종료 코드 1을 반환합니다. 테스트는 프로젝트 폴더에서 `python -m unittest discover -s tests -v`로 실행합니다.

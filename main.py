from souqsmart.core.config import GEMINI_MODEL, validate_settings


def main():
    print("SouqSmart startup check")
    print(f"Configured Gemini model: {GEMINI_MODEL}")

    try:
        validate_settings()
        print("Gemini API key: configured")
    except ValueError as error:
        print(f"Configuration notice: {error}")


if __name__ == "__main__":
    main()

"""
Seeded Faker synthetic replacement value generator implementation.
"""

import random
from src.core.models import ResolvedPIIEntity
from src.mapper.base import IMapper
from src.utils.exceptions import MapperError

# Import Faker safely
try:
    from faker import Faker
    HAS_FAKER = True
except ImportError:
    HAS_FAKER = False


class FakerMapper(IMapper):
    """Generates realistic Indian locale synthetic replacement text using Faker."""

    def __init__(self) -> None:
        """Initializes the Faker generators."""
        if not HAS_FAKER:
            raise MapperError("Faker library is not installed. Please run: pip install faker")

    def _generate_pan(self, r: random.Random) -> str:
        """Generates a valid format PAN number: 5 letters, 4 digits, 1 letter."""
        letters = "".join(r.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(5))
        digits = "".join(r.choice("0123456789") for _ in range(4))
        last_letter = r.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        return f"{letters}{digits}{last_letter}"

    def _generate_aadhaar(self, r: random.Random) -> str:
        """Generates a valid format Aadhaar number containing 12 digits."""
        # Generating 12 digits, keeping a clean layout spacer structure
        parts = ["".join(r.choice("0123456789") for _ in range(4)) for _ in range(3)]
        return " ".join(parts)

    def _generate_cin(self, r: random.Random) -> str:
        """Generates a valid corporate CIN code: e.g. U28129PN1979PLC141032."""
        l = r.choice(["U", "L"])
        industry = "".join(r.choice("0123456789") for _ in range(5))
        state = "".join(r.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(2))
        year = str(r.randint(1950, 2025))
        ownership = r.choice(["PLC", "PTC", "GOI", "SGC"])
        registration = "".join(r.choice("0123456789") for _ in range(6))
        return f"{l}{industry}{state}{year}{ownership}{registration}"

    def generate_fake(self, entity: ResolvedPIIEntity, seed: int) -> str:
        """Deterministically generates a synthetic replacement string for a ResolvedPIIEntity.

        Args:
            entity: Target ResolvedPIIEntity.
            seed: Numerical seed state.

        Returns:
            Seeded synthetic text.
        """
        from src.core.registry import global_registry

        # Create a localized Faker instance and seed it
        fake = Faker("en_IN")
        fake.seed_instance(seed)
        
        # Instantiate a seeded Random instance for custom formats
        r = random.Random(seed)

        t = entity.entity_type
        spec = global_registry.get_spec(t)

        if spec:
            # 1. Check for custom faker generator function
            if spec.custom_faker:
                try:
                    return spec.custom_faker(fake)
                except TypeError:
                    # Fallback if the function accepts random.Random instead of Faker
                    return spec.custom_faker(r)

            # 2. Check for standard faker provider attribute name
            if spec.faker_provider:
                provider_attr = getattr(fake, spec.faker_provider, None)
                if provider_attr and callable(provider_attr):
                    try:
                        val = provider_attr()
                        # If it's a date or address object, clean/format it
                        if hasattr(val, "strftime"):
                            return val.strftime("%B %d, %Y")
                        if isinstance(val, str) and "\n" in val:
                            return val.replace("\n", ", ")
                        return str(val)
                    except Exception:
                        pass

        # 3. Legacy Fallback Routing (Keep compatibility with existing formats)
        if t == "PERSON":
            return fake.name()
        elif t == "EMAIL":
            name_parts = fake.first_name().lower()
            return f"{name_parts}@{fake.free_email_domain()}"
        elif t == "PHONE":
            mobile_start = r.choice(["7", "8", "9"])
            mobile_rest = "".join(r.choice("0123456789") for _ in range(9))
            return f"+91 {mobile_start}{mobile_rest}"
        elif t == "ADDRESS":
            return fake.address().replace("\n", ", ")
        elif t == "PAN":
            return self._generate_pan(r)
        elif t == "AADHAAR":
            return self._generate_aadhaar(r)
        elif t == "CIN":
            return self._generate_cin(r)
        elif t == "GSTIN":
            pan_val = self._generate_pan(r)
            return f"27{pan_val}1Z5"
        elif t == "DIN":
            return "".join(r.choice("0123456789") for _ in range(8))
        elif t == "COMPANY":
            suffix = r.choice(["Private Limited", "Limited", "LLP"])
            return f"{fake.company()} {suffix}"
        elif t == "DATE":
            date_obj = fake.date_of_birth(minimum_age=18, maximum_age=70)
            return date_obj.strftime("%B %d, %Y")
        elif t == "CREDIT_CARD":
            return fake.credit_card_number()
        elif t == "SSN":
            return fake.ssn()
        elif t == "IP_ADDRESS":
            return fake.ipv4()
        elif t == "URL":
            return fake.url()

        # Default fallback representation
        return f"[FAKE_{t}_{seed % 1000:03d}]"


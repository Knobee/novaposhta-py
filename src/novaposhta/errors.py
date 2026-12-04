"""Exceptions raised by the Nova Poshta client."""


class NovaPoshtaError(Exception):
    """Base class for every error this package raises."""


class ConfigError(NovaPoshtaError):
    """The client has no usable API key."""


class NetworkError(NovaPoshtaError):
    """The request never produced a JSON envelope."""


class ApiError(NovaPoshtaError):
    """The endpoint answered with success: false.

    Nova Poshta returns HTTP 200 even for a failure. The success field is the
    only reliable signal, so the client raises this instead of trusting the
    status code.
    """

    def __init__(self, model, method, errors=None, error_codes=None):
        self.model = model
        self.method = method
        self.errors = list(errors or [])
        self.error_codes = [str(code) for code in (error_codes or [])]
        text = "; ".join(str(item) for item in self.errors) or "unknown error"
        super().__init__("%s.%s: %s" % (model, method, text))

    @property
    def is_auth_failure(self):
        """True when the key was missing or invalid.

        Nova Poshta reports bad credentials as the string "User is undefined"
        inside errors, not as HTTP 401.
        """
        return any("User is undefined" in str(item) for item in self.errors)

    @property
    def is_rate_limited(self):
        """True when Nova Poshta refused the call as too many requests.

        It says so in errors ("To many requests", their spelling) over HTTP
        200, not with HTTP 429.
        """
        return any("many requests" in str(item).lower() for item in self.errors)

class AnalysisError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


class LimitExceeded(AnalysisError):
    def __init__(self, message: str):
        super().__init__("limit_exceeded", message, 413)

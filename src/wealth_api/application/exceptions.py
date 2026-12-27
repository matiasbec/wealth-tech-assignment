class ClientAlreadyExists(Exception):
    """A client with the same normalized name and email already exists."""


class ClientNotFound(Exception):
    pass


class EmbeddingFailed(Exception):
    pass


class DocumentTooLarge(Exception):
    pass


class EmptyDocument(Exception):
    pass


class InvalidSearchQuery(Exception):
    pass

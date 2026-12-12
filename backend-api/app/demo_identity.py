"""Public demo credentials identify a fixture actor; this is not authentication for production."""
from hashlib import sha256


class DemoIdentity:
    def __init__(self, repository):
        self.repository = repository

    def resolve(self, authorization_headers):
        # Duplicate headers and ambiguous credentials never select an actor.
        if len(authorization_headers) != 1:
            return None
        parts = authorization_headers[0].split()
        if len(parts) != 2 or parts[0].lower() != "bearer" or len(parts[1]) > 256:
            return None
        return self.repository.resolve_actor(sha256(parts[1].encode("utf-8")).hexdigest())


class S04DemoRoles:
    """Fixed synthetic S04 roles keyed by credential digest; the README lists the public values."""
    DIGESTS = {
        "2b71d6013123516a116e47c0972f95c57629ba30ce271e91b41933b365bd54cd": "operator",
        "8b1323070468ad45880c63f411fc5a1e6a94bc793c187c93da2a97c14982f8f9": "viewer",
    }

    def resolve_actor(self, credential_digest):
        return self.DIGESTS.get(credential_digest)

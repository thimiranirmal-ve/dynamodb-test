from typing import Optional
import os
from pynamodb.models import Model
from pynamodb.attributes import UnicodeAttribute, NumberAttribute, MapAttribute, UTCDateTimeAttribute, BooleanAttribute
from pynamodb.indexes import GlobalSecondaryIndex, AllProjection


REGION = os.getenv("AWS_REGION") or "eu-west-2"


class GSI1Index(GlobalSecondaryIndex):
    class Meta:
        projection = AllProjection()
        region = REGION
        index_name = "GSI1"

    GSI1PK = UnicodeAttribute(hash_key=True)
    GSI1SK = UnicodeAttribute(range_key=True)


class GSI2Index(GlobalSecondaryIndex):
    class Meta:
        projection = AllProjection()
        region = REGION
        index_name = "GSI2"

    GSI2PK = UnicodeAttribute(hash_key=True)
    GSI2SK = UnicodeAttribute(range_key=True)


class ConversationItem(Model):
    class Meta:
        table_name = "chat-runtime-dev"
        region = REGION

    # Primary keys
    PK = UnicodeAttribute(hash_key=True)
    SK = UnicodeAttribute(range_key=True)

    # Attributes
    tenant_id = UnicodeAttribute(null=True)
    conversation_id = UnicodeAttribute(null=True)
    title = UnicodeAttribute(null=True)
    status = UnicodeAttribute(null=True)
    archived = NumberAttribute(null=True)
    created_at = UnicodeAttribute(null=True)
    created_by = NumberAttribute(null=True)
    modified_at = UnicodeAttribute(null=True)
    modified_by = NumberAttribute(null=True)
    last_activity_ts = UnicodeAttribute(null=True)
    creator_user_id = UnicodeAttribute(null=True)

    # GSI attributes
    GSI1PK = UnicodeAttribute(null=True)
    GSI1SK = UnicodeAttribute(null=True)
    GSI2PK = UnicodeAttribute(null=True)
    GSI2SK = UnicodeAttribute(null=True)

    # Message fields
    message_id = UnicodeAttribute(null=True)
    role = UnicodeAttribute(null=True)
    author_user_id = UnicodeAttribute(null=True)
    # content is a map; store as string JSON or MapAttribute; here use MapAttribute via nested
    class ContentMap(MapAttribute):
        text = UnicodeAttribute(null=True)

    content = ContentMap(null=True)
    feedback = UnicodeAttribute(null=True)
    like = NumberAttribute(null=True)
    metadata = MapAttribute(null=True)

    # Index objects
    gsi1 = GSI1Index()
    gsi2 = GSI2Index()

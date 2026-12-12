"""Common participant-visible receipt contract for HTTP and JSONL."""

from marketworld.api.schemas import ActionReceiptResponse, ParticipantTradeView
from marketworld.market.models import Side
from marketworld.participants.service import ActionReceipt
from marketworld.storage.sqlite import StorageError

_REJECTED_ACTION_MESSAGE = "Action was rejected"


def participant_receipt(receipt: ActionReceipt) -> ActionReceiptResponse:
    """Remove counterparty identifiers from the public receipt representation."""
    participant_id = receipt.participant_id
    trades: list[ParticipantTradeView] = []
    for trade in receipt.trades:
        is_buyer = trade.buyer_id == participant_id
        is_seller = trade.seller_id == participant_id
        if not is_buyer and not is_seller:
            raise StorageError("action receipt trade does not belong to its participant")
        if is_buyer:
            trades.append(ParticipantTradeView(
                trade_id=trade.trade_id,
                instrument_id=trade.instrument_id,
                side=Side.BUY,
                order_id=trade.buy_order_id,
                price_ticks=trade.price_ticks,
                quantity=trade.quantity,
                executed_at=trade.executed_at,
            ))
        if is_seller:
            trades.append(ParticipantTradeView(
                trade_id=trade.trade_id,
                instrument_id=trade.instrument_id,
                side=Side.SELL,
                order_id=trade.sell_order_id,
                price_ticks=trade.price_ticks,
                quantity=trade.quantity,
                executed_at=trade.executed_at,
            ))
    return ActionReceiptResponse(
        action_id=receipt.action_id,
        run_id=receipt.run_id,
        participant_id=receipt.participant_id,
        action_type=receipt.action_type,
        accepted=receipt.accepted,
        accepted_tick=receipt.accepted_tick,
        market_revision=receipt.market_revision,
        trades=trades,
        cancelled_order_id=receipt.cancelled_order_id,
        remaining_quantity=receipt.remaining_quantity,
        released_cash_minor=receipt.released_cash_minor,
        error_code=receipt.error_code,
        error_message=(
            receipt.error_message if receipt.accepted else _REJECTED_ACTION_MESSAGE
        ),
    )

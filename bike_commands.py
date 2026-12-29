"""Discord commands and interactive views for the fixed-gear bike game."""

from __future__ import annotations

import asyncio
import math
import uuid
from typing import Any

import discord
from discord import app_commands

from bike_game import (
    BIKE_CATALOG,
    BUILD_CATEGORIES,
    CATEGORY_LABELS,
    ITEM_BY_ID,
    PURCHASABLE_CATEGORIES,
    SELL_RETURN_RATE,
    auto_bike_name,
    bike_market_value,
    bike_score,
    bike_title,
    ensure_bike_player,
    get_owned_qty,
    get_price,
    item_by_id,
    render_bike_preview,
    set_price,
)

_DEPS: dict[str, Any] = {}
_TRADE_LOCK = asyncio.Lock()


def configure_bike_commands(
    *,
    load_stock_data,
    save_stock_data,
    ensure_guild,
    ensure_player,
    fmt_won,
    is_dev,
) -> None:
    _DEPS.update(
        load_stock_data=load_stock_data,
        save_stock_data=save_stock_data,
        ensure_guild=ensure_guild,
        ensure_player=ensure_player,
        fmt_won=fmt_won,
        is_dev=is_dev,
    )


def _deps():
    if not _DEPS:
        raise RuntimeError("Bike commands have not been configured")
    return _DEPS


def _guild_context(guild_id):
    deps = _deps()
    data = deps["load_stock_data"]()
    guild_data = deps["ensure_guild"](data, guild_id)
    return data, guild_data


def _find_bike(guild_data: dict, user_id: int | str, bike_id: str) -> dict | None:
    bike_player = guild_data.get("bike_players", {}).get(str(user_id), {})
    return next(
        (bike for bike in bike_player.get("bikes", []) if str(bike.get("id")) == str(bike_id)),
        None,
    )


def _bike_choices(guild_data: dict, user_id: int | str, current: str = ""):
    bike_player = guild_data.get("bike_players", {}).get(str(user_id), {})
    choices = []
    for bike in bike_player.get("bikes", []):
        bike_id = str(bike.get("id", ""))
        name = str(bike.get("name", "픽시"))[:28]
        title = bike_title(bike)[:54]
        label = f"{name} · ID {bike_id} · {title}"
        if current.casefold() not in label.casefold() and current.casefold() not in bike_id.casefold():
            continue
        choices.append(app_commands.Choice(name=label[:100], value=bike_id))
    return choices[:25]


def _part_autocomplete(category: str, *, owned_only: bool = False):
    async def autocomplete(interaction: discord.Interaction, current: str):
        if interaction.guild_id is None:
            return []
        _, guild_data = _guild_context(interaction.guild_id)
        bike_player = guild_data.get("bike_players", {}).get(str(interaction.user.id), {"parts": {}})
        needle = current.casefold()
        result = []
        for item in BIKE_CATALOG[category]:
            if needle and needle not in item["name"].casefold() and needle not in item["id"].casefold():
                continue
            qty = get_owned_qty(bike_player, item["id"])
            if owned_only and qty < 1:
                continue
            if owned_only:
                label = f"{item['name']} · 보유 {qty}개"
            else:
                label = f"{item['name']} · {_deps()['fmt_won'](get_price(guild_data, item['id']))}"
            result.append(app_commands.Choice(name=label[:100], value=item["id"]))
        return result[:25]

    return autocomplete


async def _require_guild(interaction: discord.Interaction) -> bool:
    if interaction.guild_id is not None:
        return True
    await interaction.response.send_message("픽시 게임은 서버 안에서만 이용할 수 있어요.", ephemeral=True)
    return False


async def _buy_part(interaction: discord.Interaction, category: str, item_id: str, quantity: int):
    if not await _require_guild(interaction):
        return
    found = item_by_id(item_id)
    if found is None or found[0] != category:
        await interaction.response.send_message("목록에서 해당 부품을 선택해 주세요.", ephemeral=True)
        return
    data, guild_data = _guild_context(interaction.guild_id)
    item = found[1]
    price = get_price(guild_data, item_id)
    if price < 1:
        await interaction.response.send_message("이 부품은 매입할 수 없는 기본 구성품이에요.", ephemeral=True)
        return
    total = price * quantity
    stock_player = _deps()["ensure_player"](guild_data, interaction.user.id)
    bike_player = ensure_bike_player(guild_data, interaction.user.id)
    cash = int(stock_player.get("cash", 0))
    if total > cash:
        await interaction.response.send_message(
            f"현금이 부족해요. 필요한 금액은 {_deps()['fmt_won'](total)}, 보유 현금은 {_deps()['fmt_won'](cash)}예요.",
            ephemeral=True,
        )
        return

    entry = bike_player["parts"].setdefault(item_id, {"qty": 0, "avg_cost": price})
    old_qty = max(0, int(entry.get("qty", 0)))
    old_avg = float(entry.get("avg_cost", price))
    new_qty = old_qty + quantity
    entry["qty"] = new_qty
    entry["avg_cost"] = int(round((old_qty * old_avg + total) / new_qty))
    stock_player["cash"] = cash - total
    _deps()["save_stock_data"](data)
    await interaction.response.send_message(
        f"✅ **{item['name']}** {quantity}개를 매입했어요. ({_deps()['fmt_won'](total)})\n"
        f"남은 현금: {_deps()['fmt_won'](stock_player['cash'])} · 보유 수량: {new_qty}개"
    )


async def _sell_part(interaction: discord.Interaction, category: str, item_id: str, quantity: int):
    if not await _require_guild(interaction):
        return
    found = item_by_id(item_id)
    if found is None or found[0] != category:
        await interaction.response.send_message("목록에서 해당 부품을 선택해 주세요.", ephemeral=True)
        return
    data, guild_data = _guild_context(interaction.guild_id)
    item = found[1]
    bike_player = ensure_bike_player(guild_data, interaction.user.id)
    entry = bike_player["parts"].get(item_id)
    owned = get_owned_qty(bike_player, item_id)
    if entry is None or owned < quantity:
        await interaction.response.send_message(
            f"**{item['name']}** 보유 수량이 부족해요. 현재 {owned}개예요.", ephemeral=True
        )
        return

    stock_player = _deps()["ensure_player"](guild_data, interaction.user.id)
    avg_cost = max(1, int(round(float(entry.get("avg_cost", get_price(guild_data, item_id))))))
    refund = max(1, math.floor(avg_cost * quantity * SELL_RETURN_RATE))
    remaining = owned - quantity
    if remaining:
        entry["qty"] = remaining
    else:
        bike_player["parts"].pop(item_id, None)
    stock_player["cash"] = int(stock_player.get("cash", 0)) + refund
    _deps()["save_stock_data"](data)
    await interaction.response.send_message(
        f"✅ **{item['name']}** {quantity}개를 판매했어요. 매입 평균가의 90%인 "
        f"{_deps()['fmt_won'](refund)}을 받았어요.\n남은 보유 수량: {remaining}개 · 현금: {_deps()['fmt_won'](stock_player['cash'])}"
    )


class BikeBuilderView(discord.ui.View):
    def __init__(self, owner_id: int, guild_id: int, selected: dict[str, str]):
        super().__init__(timeout=600)
        self.owner_id = owner_id
        self.guild_id = guild_id
        self.selected = dict(selected)
        self.message: discord.Message | None = None
        self.selects: dict[str, discord.ui.Select] = {}
        _, guild_data = _guild_context(guild_id)
        bike_player = guild_data.get("bike_players", {}).get(str(owner_id), {"parts": {}})

        for row, category in enumerate(BUILD_CATEGORIES):
            options = []
            for item in BIKE_CATALOG[category]:
                if category == "saddle":
                    label = item["name"]
                    description = "무료 기본 안장"
                else:
                    qty = get_owned_qty(bike_player, item["id"])
                    label = f"{item['name']} · {_deps()['fmt_won'](get_price(guild_data, item['id']))}"
                    description = f"보유 {qty}개" if qty else "미보유 · 미리보기 가능, 조립 전 매입 필요"
                options.append(
                    discord.SelectOption(
                        label=label[:100],
                        value=item["id"],
                        description=description[:100],
                        default=self.selected.get(category) == item["id"],
                    )
                )
            select = discord.ui.Select(
                placeholder=f"{CATEGORY_LABELS[category]} 선택",
                min_values=1,
                max_values=1,
                options=options,
                row=row,
            )

            async def callback(interaction: discord.Interaction, category=category, select=select):
                self.selected[category] = select.values[0]
                await self._update(interaction)

            select.callback = callback
            self.selects[category] = select
            self.add_item(select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("이 조립 창을 연 사람만 조작할 수 있어요.", ephemeral=True)
            return False
        return True

    def _embed(self, guild_data: dict, bike_player: dict) -> discord.Embed:
        embed = discord.Embed(
            title="🚲 픽시 조립 창",
            description="아래 메뉴에서 부품을 골라 미리보기를 바꿔 보세요. 보유하지 않은 부품도 미리보기는 가능해요.",
            color=discord.Color.dark_teal(),
        )
        for category in BUILD_CATEGORIES:
            item_id = self.selected[category]
            found = item_by_id(item_id)
            item = found[1] if found else BIKE_CATALOG[category][0]
            if category == "saddle":
                status = "기본 제공 · 무료"
            else:
                qty = get_owned_qty(bike_player, item["id"])
                status = f"보유 {qty}개" if qty else f"매입 필요 · {_deps()['fmt_won'](get_price(guild_data, item['id']))}"
            embed.add_field(name=CATEGORY_LABELS[category], value=f"**{item['name']}**\n{status}", inline=True)
        embed.set_footer(text="조립에는 프레임·휠·핸들바 각 1개가 필요합니다. 기본 안장 제공 · 브레이크 미표시")
        embed.set_image(url="attachment://bike-preview.png")
        return embed

    async def _update(self, interaction: discord.Interaction):
        _, guild_data = _guild_context(self.guild_id)
        bike_player = guild_data.get("bike_players", {}).get(str(self.owner_id), {"parts": {}})
        for category, select in self.selects.items():
            for option in select.options:
                option.default = option.value == self.selected[category]
        embed = self._embed(guild_data, bike_player)
        file = discord.File(render_bike_preview(self.selected), filename="bike-preview.png")
        await interaction.response.edit_message(embed=embed, view=self, attachments=[file])

    @discord.ui.button(label="미리보기 갱신", style=discord.ButtonStyle.secondary, row=4, emoji="🖼️")
    async def refresh_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._update(interaction)

    @discord.ui.button(label="조립 완료", style=discord.ButtonStyle.success, row=4, emoji="🔧")
    async def save_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        _, guild_data = _guild_context(self.guild_id)
        bike_player = guild_data.get("bike_players", {}).get(str(self.owner_id), {"parts": {}})
        missing = []
        for category in PURCHASABLE_CATEGORIES:
            item_id = self.selected[category]
            found = item_by_id(item_id)
            if found is None or found[0] != category or get_owned_qty(bike_player, item_id) < 1:
                selected_item = next((item for item in BIKE_CATALOG[category] if item["id"] == item_id), None)
                missing.append(selected_item["name"] if selected_item else CATEGORY_LABELS[category])
        if missing:
            await interaction.response.send_message(
                "아직 없는 부품이 있어요: " + ", ".join(f"**{name}**" for name in missing) +
                "\n`/픽시상점`에서 가격을 보고 해당 매입 명령어로 먼저 구매해 주세요.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(BikeNameModal(self))

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class BikeNameModal(discord.ui.Modal):
    def __init__(self, builder: BikeBuilderView):
        super().__init__(title="픽시 조립 완료")
        self.builder = builder
        self.name_field = discord.ui.TextInput(
            label="자전거 이름 (비우면 자동 이름)",
            placeholder="예: 출퇴근 픽시",
            required=False,
            max_length=32,
        )
        self.add_item(self.name_field)

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.user.id != self.builder.owner_id:
            await interaction.response.send_message("이 조립 창을 연 사람만 완료할 수 있어요.", ephemeral=True)
            return
        data, guild_data = _guild_context(self.builder.guild_id)
        bike_player = ensure_bike_player(guild_data, self.builder.owner_id)
        missing = []
        for category in PURCHASABLE_CATEGORIES:
            item_id = self.builder.selected[category]
            found = item_by_id(item_id)
            if found is None or found[0] != category or get_owned_qty(bike_player, item_id) < 1:
                missing.append(category)
        if missing:
            names = ", ".join(CATEGORY_LABELS[category] for category in missing)
            await interaction.response.send_message(
                f"조립 중 부품이 바뀌었거나 부족해졌어요. 다시 확인해 주세요: {names}", ephemeral=True
            )
            return

        parts = dict(self.builder.selected)
        for category in PURCHASABLE_CATEGORIES:
            item_id = parts[category]
            entry = bike_player["parts"][item_id]
            entry["qty"] = get_owned_qty(bike_player, item_id) - 1
            if entry["qty"] <= 0:
                bike_player["parts"].pop(item_id, None)
        name = str(self.name_field.value).strip() or auto_bike_name(bike_player)
        bike = {"id": uuid.uuid4().hex[:10], "name": name, "parts": parts}
        bike_player["bikes"].append(bike)
        _deps()["save_stock_data"](data)

        embed = discord.Embed(
            title=f"✅ {name} 조립 완료",
            description=f"{bike_title(bike)}\n게임용 가상 속도 점수: **{bike_score(bike)}/100** · 현재 부품 시세 합계: **{_deps()['fmt_won'](bike_market_value(guild_data, bike))}**",
            color=discord.Color.green(),
        )
        embed.set_footer(text="가상 점수만 표시하며 실제 주행속도나 성능을 뜻하지 않습니다. 브레이크는 미표시")
        embed.set_image(url="attachment://bike-preview.png")
        file = discord.File(render_bike_preview(parts), filename="bike-preview.png")
        await interaction.response.send_message(embed=embed, file=file, ephemeral=True)
        self.builder.stop()
        if self.builder.message:
            try:
                await self.builder.message.edit(view=None)
            except discord.HTTPException:
                pass


class BikeTradeView(discord.ui.View):
    def __init__(
        self,
        guild_id: int,
        proposer_id: int,
        recipient_id: int,
        proposer_name: str,
        recipient_name: str,
        proposer_bike: dict,
        recipient_bike: dict,
        proposer_value: int,
        recipient_value: int,
    ):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.proposer_id = proposer_id
        self.recipient_id = recipient_id
        self.proposer_name = proposer_name
        self.recipient_name = recipient_name
        self.proposer_bike = dict(proposer_bike)
        self.recipient_bike = dict(recipient_bike)
        self.proposer_value = proposer_value
        self.recipient_value = recipient_value
        self.consented: set[int] = set()
        self.phase = "consent"
        self.high_value_owner = (
            proposer_id if proposer_value > recipient_value else recipient_id if recipient_value > proposer_value else None
        )
        self.result_text = ""
        self.message: discord.Message | None = None
        self._sync_buttons()

    def _sync_buttons(self):
        for child in self.children:
            if not isinstance(child, discord.ui.Button):
                continue
            if child.label == "동의":
                child.disabled = self.phase != "consent"
            elif child.label == "가치 차이 추가 확인":
                child.disabled = self.phase != "extra"
            else:
                child.disabled = self.phase in {"done", "declined", "expired"}

    def _embed(self) -> discord.Embed:
        fmt = _deps()["fmt_won"]
        embed = discord.Embed(title="🤝 픽시 자전거 대차 제안", color=discord.Color.gold())
        embed.add_field(
            name=f"{self.proposer_name}님이 내놓는 자전거",
            value=f"**{self.proposer_bike.get('name', '픽시')}**\n{bike_title(self.proposer_bike)}\n현재 시세 합계: {fmt(self.proposer_value)}",
            inline=True,
        )
        embed.add_field(
            name=f"{self.recipient_name}님이 내놓는 자전거",
            value=f"**{self.recipient_bike.get('name', '픽시')}**\n{bike_title(self.recipient_bike)}\n현재 시세 합계: {fmt(self.recipient_value)}",
            inline=True,
        )
        if self.phase == "consent":
            lines = [
                f"{self.proposer_name}: {'✅ 동의' if self.proposer_id in self.consented else '⌛ 대기'}",
                f"{self.recipient_name}: {'✅ 동의' if self.recipient_id in self.consented else '⌛ 대기'}",
            ]
            if self.proposer_value != self.recipient_value:
                high_name = self.proposer_name if self.high_value_owner == self.proposer_id else self.recipient_name
                difference = abs(self.proposer_value - self.recipient_value)
                lines.append(f"시세 차이 {fmt(difference)} · 양쪽 동의 후 {high_name}님이 한 번 더 확인해야 완료돼요.")
            else:
                lines.append("두 사람 모두 동의하면 교환돼요.")
            embed.description = "\n".join(lines)
        elif self.phase == "extra":
            high_name = self.proposer_name if self.high_value_owner == self.proposer_id else self.recipient_name
            embed.description = (
                f"양쪽 동의를 받았어요. 더 높은 시세의 자전거를 내놓는 **{high_name}님**이 "
                f"`가치 차이 추가 확인`을 눌러야 교환이 완료돼요."
            )
        else:
            embed.description = self.result_text or "거래가 종료됐어요."
        embed.set_footer(text="시세는 현재 서버의 관리자 설정 가격 기준입니다. 실제 중고 시세나 현금 거래가 아닙니다.")
        return embed

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in {self.proposer_id, self.recipient_id}:
            await interaction.response.send_message("이 대차 제안의 두 당사자만 응답할 수 있어요.", ephemeral=True)
            return False
        return True

    async def _finish_trade(self) -> None:
        async with _TRADE_LOCK:
            data, guild_data = _guild_context(self.guild_id)
            proposer_player = ensure_bike_player(guild_data, self.proposer_id)
            recipient_player = ensure_bike_player(guild_data, self.recipient_id)
            proposer_index = next(
                (i for i, bike in enumerate(proposer_player["bikes"]) if bike.get("id") == self.proposer_bike.get("id")),
                None,
            )
            recipient_index = next(
                (i for i, bike in enumerate(recipient_player["bikes"]) if bike.get("id") == self.recipient_bike.get("id")),
                None,
            )
            if proposer_index is None or recipient_index is None:
                self.phase = "done"
                self.result_text = "❌ 제안된 자전거를 더 이상 보유하고 있지 않아 대차를 취소했어요. 아무것도 교환되지 않았어요."
                self._sync_buttons()
                return
            proposer_bike = proposer_player["bikes"].pop(proposer_index)
            recipient_bike = recipient_player["bikes"].pop(recipient_index)
            proposer_player["bikes"].append(recipient_bike)
            recipient_player["bikes"].append(proposer_bike)
            _deps()["save_stock_data"](data)
            self.phase = "done"
            self.result_text = "✅ 두 자전거를 교환했어요. 대차가 완료됐습니다."
            self._sync_buttons()

    @discord.ui.button(label="동의", style=discord.ButtonStyle.success, emoji="✅", row=0)
    async def consent_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.phase != "consent":
            await interaction.response.send_message("지금은 일반 동의를 받는 단계가 아니에요.", ephemeral=True)
            return
        if interaction.user.id in self.consented:
            await interaction.response.send_message("이미 동의했어요.", ephemeral=True)
            return
        self.consented.add(interaction.user.id)
        if self.proposer_id in self.consented and self.recipient_id in self.consented:
            if self.proposer_value == self.recipient_value:
                await self._finish_trade()
            else:
                self.phase = "extra"
                self._sync_buttons()
        await interaction.response.edit_message(embed=self._embed(), view=self)

    @discord.ui.button(label="가치 차이 추가 확인", style=discord.ButtonStyle.primary, emoji="🔒", row=0)
    async def extra_confirm_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.phase != "extra":
            await interaction.response.send_message("양쪽 동의가 끝난 뒤에만 추가 확인할 수 있어요.", ephemeral=True)
            return
        if interaction.user.id != self.high_value_owner:
            await interaction.response.send_message("더 높은 시세의 자전거를 내놓는 사람만 추가 확인할 수 있어요.", ephemeral=True)
            return
        await self._finish_trade()
        await interaction.response.edit_message(embed=self._embed(), view=self)

    @discord.ui.button(label="거절 / 취소", style=discord.ButtonStyle.danger, emoji="✖️", row=0)
    async def reject_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.phase in {"done", "declined", "expired"}:
            await interaction.response.send_message("이미 종료된 대차 제안이에요.", ephemeral=True)
            return
        self.phase = "declined"
        self.result_text = f"❌ {interaction.user.display_name}님이 대차를 거절하거나 취소했어요."
        self._sync_buttons()
        await interaction.response.edit_message(embed=self._embed(), view=self)

    async def on_timeout(self):
        if self.phase not in {"done", "declined"}:
            self.phase = "expired"
            self.result_text = "⌛ 응답 시간이 지나 대차 제안이 만료됐어요. 아무것도 교환되지 않았습니다."
        self._sync_buttons()
        if self.message:
            try:
                await self.message.edit(embed=self._embed(), view=self)
            except discord.HTTPException:
                pass


class BikePriceModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="픽시 부품 시세 설정")
        self.item_field = discord.ui.TextInput(
            label="부품 이름 또는 ID",
            placeholder="예: 룩 T20 또는 look_t20 (픽시상점에서 확인)",
            required=True,
            max_length=80,
        )
        self.price_field = discord.ui.TextInput(
            label="새 가격 (원)",
            placeholder="예: 2500000",
            required=True,
            max_length=20,
        )
        self.add_item(self.item_field)
        self.add_item(self.price_field)

    async def on_submit(self, interaction: discord.Interaction):
        if not _deps()["is_dev"](interaction.user.id):
            await interaction.response.send_message("개발자 모드가 필요해요. 다시 로그인해 주세요.", ephemeral=True)
            return
        if interaction.guild_id is None:
            await interaction.response.send_message("가격은 대상 서버 안에서 설정해야 해요.", ephemeral=True)
            return
        needle = str(self.item_field.value).strip().casefold()
        target = None
        for item_id, (category, item) in ITEM_BY_ID.items():
            if category not in PURCHASABLE_CATEGORIES:
                continue
            if needle == item_id.casefold() or needle == item["name"].casefold():
                target = item_id
                break
        if target is None:
            await interaction.response.send_message("부품 이름 또는 ID를 찾지 못했어요. `/픽시상점`에서 확인해 주세요.", ephemeral=True)
            return
        raw_price = str(self.price_field.value).strip().replace(",", "").replace("원", "")
        try:
            price = int(raw_price)
        except ValueError:
            await interaction.response.send_message("가격은 숫자만 입력해 주세요.", ephemeral=True)
            return
        if not 1 <= price <= 100_000_000:
            await interaction.response.send_message("가격은 1원부터 100,000,000원까지 설정할 수 있어요.", ephemeral=True)
            return
        data, guild_data = _guild_context(interaction.guild_id)
        old_price = get_price(guild_data, target)
        set_price(guild_data, target, price)
        _deps()["save_stock_data"](data)
        _, item = item_by_id(target)
        await interaction.response.send_message(
            f"✅ 이 서버의 **{item['name']}** 가격을 {_deps()['fmt_won'](old_price)} → {_deps()['fmt_won'](price)}으로 바꿨어요.",
            ephemeral=True,
        )


def register_bike_commands(bot: discord.Client):
    """Register the user-facing slash commands after their data callbacks are configured."""

    frame_buy_autocomplete = _part_autocomplete("frame")
    wheel_buy_autocomplete = _part_autocomplete("wheel")
    bar_buy_autocomplete = _part_autocomplete("handlebar")
    frame_sell_autocomplete = _part_autocomplete("frame", owned_only=True)
    wheel_sell_autocomplete = _part_autocomplete("wheel", owned_only=True)
    bar_sell_autocomplete = _part_autocomplete("handlebar", owned_only=True)

    @bot.tree.command(name="픽시상점", description="픽시 프레임·휠·핸들바의 기본 가격을 봅니다")
    async def bike_shop(interaction: discord.Interaction):
        if not await _require_guild(interaction):
            return
        _, guild_data = _guild_context(interaction.guild_id)
        embed = discord.Embed(
            title="🚲 픽시 부품 상점",
            description="가격은 서버별 관리자 설정값이며, 기본 안장은 조립 때 무료 제공돼요.",
            color=discord.Color.teal(),
        )
        for category in PURCHASABLE_CATEGORIES:
            lines = [
                f"**{item['name']}** — {_deps()['fmt_won'](get_price(guild_data, item['id']))}"
                for item in BIKE_CATALOG[category]
            ]
            embed.add_field(name=CATEGORY_LABELS[category], value="\n".join(lines), inline=False)
        embed.set_footer(text="기본가는 온라인 신품·중고 매물 참고용 추정치입니다. 판매 환급은 평균 매입가의 90%")
        await interaction.response.send_message(embed=embed)

    @bot.tree.command(name="프레임매입", description="픽시 프레임을 매입합니다")
    @app_commands.describe(frame="매입할 프레임", quantity="매입 수량")
    @app_commands.autocomplete(frame=frame_buy_autocomplete)
    async def buy_frame(interaction: discord.Interaction, frame: str, quantity: app_commands.Range[int, 1, 99] = 1):
        await _buy_part(interaction, "frame", frame, quantity)

    @bot.tree.command(name="휠매입", description="픽시 휠을 매입합니다")
    @app_commands.describe(wheel="매입할 휠", quantity="매입 수량")
    @app_commands.autocomplete(wheel=wheel_buy_autocomplete)
    async def buy_wheel(interaction: discord.Interaction, wheel: str, quantity: app_commands.Range[int, 1, 99] = 1):
        await _buy_part(interaction, "wheel", wheel, quantity)

    @bot.tree.command(name="핸들바매입", description="픽시 핸들바를 매입합니다")
    @app_commands.describe(handlebar="매입할 핸들바", quantity="매입 수량")
    @app_commands.autocomplete(handlebar=bar_buy_autocomplete)
    async def buy_handlebar(interaction: discord.Interaction, handlebar: str, quantity: app_commands.Range[int, 1, 99] = 1):
        await _buy_part(interaction, "handlebar", handlebar, quantity)

    @bot.tree.command(name="프레임판매", description="보유한 픽시 프레임을 판매합니다 (평균 매입가의 90%)")
    @app_commands.describe(frame="판매할 프레임", quantity="판매 수량")
    @app_commands.autocomplete(frame=frame_sell_autocomplete)
    async def sell_frame(interaction: discord.Interaction, frame: str, quantity: app_commands.Range[int, 1, 99] = 1):
        await _sell_part(interaction, "frame", frame, quantity)

    @bot.tree.command(name="휠판매", description="보유한 픽시 휠을 판매합니다 (평균 매입가의 90%)")
    @app_commands.describe(wheel="판매할 휠", quantity="판매 수량")
    @app_commands.autocomplete(wheel=wheel_sell_autocomplete)
    async def sell_wheel(interaction: discord.Interaction, wheel: str, quantity: app_commands.Range[int, 1, 99] = 1):
        await _sell_part(interaction, "wheel", wheel, quantity)

    @bot.tree.command(name="핸들바판매", description="보유한 픽시 핸들바를 판매합니다 (평균 매입가의 90%)")
    @app_commands.describe(handlebar="판매할 핸들바", quantity="판매 수량")
    @app_commands.autocomplete(handlebar=bar_sell_autocomplete)
    async def sell_handlebar(interaction: discord.Interaction, handlebar: str, quantity: app_commands.Range[int, 1, 99] = 1):
        await _sell_part(interaction, "handlebar", handlebar, quantity)

    @bot.tree.command(name="자전거조립", description="부품을 골라 픽시를 미리 보고 조립합니다")
    async def bike_builder(interaction: discord.Interaction):
        if not await _require_guild(interaction):
            return
        data, guild_data = _guild_context(interaction.guild_id)
        bike_player = ensure_bike_player(guild_data, interaction.user.id)
        selected = {}
        for category in BUILD_CATEGORIES:
            owned = [item for item in BIKE_CATALOG[category] if get_owned_qty(bike_player, item["id"]) > 0]
            selected[category] = (owned or BIKE_CATALOG[category])[0]["id"]
        view = BikeBuilderView(interaction.user.id, interaction.guild_id, selected)
        embed = view._embed(guild_data, bike_player)
        file = discord.File(render_bike_preview(selected), filename="bike-preview.png")
        await interaction.response.send_message(embed=embed, file=file, view=view, ephemeral=True)
        try:
            view.message = await interaction.original_response()
        except discord.HTTPException:
            view.message = None

    @bot.tree.command(name="내자전거", description="보유한 픽시와 조립 부품을 확인합니다")
    async def my_bikes(interaction: discord.Interaction):
        if not await _require_guild(interaction):
            return
        _, guild_data = _guild_context(interaction.guild_id)
        bike_player = guild_data.get("bike_players", {}).get(str(interaction.user.id), {"parts": {}, "bikes": []})
        embed = discord.Embed(title=f"🚲 {interaction.user.display_name}님의 픽시", color=discord.Color.teal())
        bikes = bike_player.get("bikes", [])
        if bikes:
            lines = []
            for bike in bikes[:12]:
                lines.append(
                    f"**{bike.get('name', '픽시')}** · {bike_title(bike)}\n"
                    f"시세 { _deps()['fmt_won'](bike_market_value(guild_data, bike))} · "
                    f"가상 속도 점수 {bike_score(bike)}/100 · ID `{bike.get('id', '')}`"
                )
            if len(bikes) > 12:
                lines.append(f"… 그 외 {len(bikes) - 12}대")
            embed.add_field(name=f"조립한 자전거 ({len(bikes)}대)", value="\n\n".join(lines)[:1024], inline=False)
        else:
            embed.description = "아직 조립한 자전거가 없어요. 부품을 매입한 뒤 `/자전거조립`을 이용해 주세요."

        owned_lines = []
        for category in PURCHASABLE_CATEGORIES:
            for item in BIKE_CATALOG[category]:
                qty = get_owned_qty(bike_player, item["id"])
                if qty:
                    entry = bike_player.get("parts", {}).get(item["id"], {})
                    avg_value = entry.get("avg_cost", get_price(guild_data, item["id"]))
                    avg_cost = int(round(float(avg_value)))
                    owned_lines.append(f"{item['name']} × {qty} · 평균 매입가 {_deps()['fmt_won'](avg_cost)}")
        embed.add_field(
            name="조립 대기 부품",
            value="\n".join(owned_lines)[:1024] if owned_lines else "보유 부품 없음",
            inline=False,
        )
        embed.set_footer(text="대차는 `/대차`에서 상대와 각자 동의해야 완료됩니다.")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def bike_autocomplete(interaction: discord.Interaction, current: str):
        if interaction.guild_id is None:
            return []
        _, guild_data = _guild_context(interaction.guild_id)
        return _bike_choices(guild_data, interaction.user.id, current)

    async def target_bike_autocomplete(interaction: discord.Interaction, current: str):
        if interaction.guild_id is None:
            return []
        namespace = getattr(interaction, "namespace", None)
        member = getattr(namespace, "member", None) if namespace is not None else None
        if member is None:
            return []
        _, guild_data = _guild_context(interaction.guild_id)
        return _bike_choices(guild_data, member.id, current)

    @bot.tree.command(name="속도계산", description="선택한 픽시의 게임용 가상 속도 점수를 계산합니다")
    @app_commands.describe(bike="볼 자전거 (한 대만 있으면 생략 가능)")
    @app_commands.autocomplete(bike=bike_autocomplete)
    async def bike_speed(interaction: discord.Interaction, bike: str = None):
        if not await _require_guild(interaction):
            return
        _, guild_data = _guild_context(interaction.guild_id)
        bike_player = guild_data.get("bike_players", {}).get(str(interaction.user.id), {"bikes": []})
        bikes = bike_player.get("bikes", [])
        if not bikes:
            await interaction.response.send_message("먼저 `/자전거조립`으로 픽시를 만들어 주세요.", ephemeral=True)
            return
        if bike is None:
            if len(bikes) != 1:
                await interaction.response.send_message("계산할 자전거를 `bike` 칸에서 선택해 주세요.", ephemeral=True)
                return
            selected_bike = bikes[0]
        else:
            selected_bike = _find_bike(guild_data, interaction.user.id, bike)
            if selected_bike is None:
                await interaction.response.send_message("그 자전거를 찾지 못했어요. `/내자전거`에서 확인해 주세요.", ephemeral=True)
                return
        score = bike_score(selected_bike)
        rank = "레전드" if score >= 96 else "엘리트" if score >= 90 else "스피드" if score >= 82 else "베이직"
        embed = discord.Embed(
            title="🎮 게임용 가상 속도 계산",
            description=(
                f"**{selected_bike.get('name', '픽시')}**\n{bike_title(selected_bike)}\n\n"
                f"가상 속도 점수: **{score}/100** · 등급: **{rank}**"
            ),
            color=discord.Color.blue(),
        )
        embed.set_footer(text="게임 점수일 뿐 실제 주행속도(km/h), 안전성 또는 실제 성능 예측이 아닙니다.")
        await interaction.response.send_message(embed=embed)

    async def my_bike_autocomplete(interaction: discord.Interaction, current: str):
        if interaction.guild_id is None:
            return []
        _, guild_data = _guild_context(interaction.guild_id)
        return _bike_choices(guild_data, interaction.user.id, current)

    async def other_bike_autocomplete(interaction: discord.Interaction, current: str):
        if interaction.guild_id is None:
            return []
        namespace = getattr(interaction, "namespace", None)
        member = getattr(namespace, "member", None) if namespace is not None else None
        if member is None:
            return []
        _, guild_data = _guild_context(interaction.guild_id)
        return _bike_choices(guild_data, member.id, current)

    @bot.tree.command(name="대차", description="상대와 서로 동의해 픽시 자전거를 교환합니다")
    @app_commands.describe(member="대차할 상대", my_bike="내가 내놓을 자전거", target_bike="상대가 내놓을 자전거")
    @app_commands.autocomplete(my_bike=my_bike_autocomplete, target_bike=other_bike_autocomplete)
    async def trade_bikes(
        interaction: discord.Interaction,
        member: discord.Member,
        my_bike: str,
        target_bike: str,
    ):
        if not await _require_guild(interaction):
            return
        if member.bot or member.id == interaction.user.id:
            await interaction.response.send_message("봇이나 자기 자신과는 대차할 수 없어요.", ephemeral=True)
            return
        _, guild_data = _guild_context(interaction.guild_id)
        proposer_bike = _find_bike(guild_data, interaction.user.id, my_bike)
        recipient_bike = _find_bike(guild_data, member.id, target_bike)
        if proposer_bike is None or recipient_bike is None:
            await interaction.response.send_message("선택한 자전거를 찾지 못했어요. 두 사람 모두 보유 중인지 확인해 주세요.", ephemeral=True)
            return
        proposer_value = bike_market_value(guild_data, proposer_bike)
        recipient_value = bike_market_value(guild_data, recipient_bike)
        view = BikeTradeView(
            interaction.guild_id,
            interaction.user.id,
            member.id,
            interaction.user.display_name,
            member.display_name,
            proposer_bike,
            recipient_bike,
            proposer_value,
            recipient_value,
        )
        await interaction.response.send_message(
            content=f"{interaction.user.mention} ↔ {member.mention} 픽시 대차 제안이에요. 아래에서 각자 동의하거나 거절해 주세요.",
            embed=view._embed(),
            view=view,
            allowed_mentions=discord.AllowedMentions(users=[interaction.user, member]),
        )
        try:
            view.message = await interaction.original_response()
        except discord.HTTPException:
            view.message = None

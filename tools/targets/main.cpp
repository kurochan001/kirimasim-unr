// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
#include <kirimasim/analysis/tables.h>
#include <slang/ast/ASTVisitor.h>
#include <slang/ast/Compilation.h>
#include <slang/syntax/SyntaxTree.h>
#include <slang/ast/TimingControl.h>
#include <slang/ast/expressions/AssignmentExpressions.h>
#include <slang/ast/expressions/ConversionExpression.h>
#include <slang/ast/expressions/LiteralExpressions.h>
#include <slang/ast/expressions/MiscExpressions.h>
#include <slang/ast/expressions/OperatorExpressions.h>
#include <slang/ast/expressions/SelectExpressions.h>
#include <slang/ast/statements/ConditionalStatements.h>
#include <slang/ast/statements/MiscStatements.h>
#include <slang/ast/symbols/BlockSymbols.h>
#include <slang/ast/symbols/CompilationUnitSymbols.h>
#include <slang/ast/symbols/InstanceSymbols.h>
#include <slang/ast/symbols/MemberSymbols.h>
#include <slang/ast/symbols/ParameterSymbols.h>
#include <slang/ast/symbols/PortSymbols.h>
#include <slang/ast/symbols/VariableSymbols.h>
#include <slang/ast/types/AllTypes.h>
#include <slang/ast/types/NetType.h>
#include <slang/ast/types/Type.h>
#include <slang/text/Json.h>
#include <slang/text/SourceManager.h>
#include <slang/util/VersionInfo.h>

#include <algorithm>
#include <fstream>
#include <iostream>
#include <map>
#include <optional>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>

namespace {
using namespace slang;
using namespace slang::ast;
using std::string;
using std::string_view;

void require(bool ok, string_view reason) {
    if (!ok)
        throw std::runtime_error(string(reason));
}

void identifier(string_view name) {
    constexpr string_view first = "_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
    require(!name.empty() && first.contains(name.front()) &&
                name.find_first_not_of("_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") ==
                    string_view::npos,
            "expected a simple identifier");
}

string digest(string_view text) {
    constexpr string_view hex = "0123456789abcdef";
    string result;
    for (auto byte : kirimasim::analysis::contentDigest(text)) {
        result += hex[byte >> 4];
        result += hex[byte & 15];
    }
    return result;
}

// Conditions read the same pre-edge state as a cover property. Accept only
// pure expressions and nonblocking writes, including in sibling arms.
class Producer {
    const SourceManager& source;
    string_view clock;
    const Symbol* clockSymbol = nullptr;
    std::set<const Symbol*> signals;
    std::set<const Symbol*> inputs;
    std::set<const Symbol*> driven;
    using Symbols = std::set<const Symbol*>;
    using Sources = std::map<const Symbol*, Symbols>; // The signals that each one is computed from.
    Sources sources;
    Symbols targets; // Of the always_comb being read.
    Sources assigned; // On this path of it. A target without an entry has its old value.
    JsonWriter json;
    size_t count = 0;

    void field(string_view key, string_view value) {
        json.writeProperty(key);
        json.writeValue(value);
    }

    void number(string_view key, uint64_t value) {
        json.writeProperty(key);
        json.writeValue(value);
    }

    string point(SourceLocation loc, string_view condition, string_view arm = {}, string_view parent = {},
                 size_t ordinal = 0) {
        require(loc.valid() && source.isFileLoc(loc), "statement has no file location");
        const auto line = source.getLineNumber(loc);
        const auto column = source.getColumnNumber(loc);
        const string id = "s" + std::to_string(line) + "_" + std::to_string(column) +
                          (arm.empty() ? "" : "_" + string(arm));
        json.startObject();
        field("id", id);
        field("kind", arm.empty() ? "line" : "branch");
        field("instance", "");
        number("line", line);
        number("column", column);
        number("ordinal", ordinal);
        field("arm", arm);
        field("condition", condition);
        if (!parent.empty())
            field("parent", parent);
        json.endObject();
        ++count;
        return id;
    }

    // A localparam or a value of an enum, which are the same in every instance.
    static const ConstantValue* named(const Expression& expr) {
        if (expr.kind != ExpressionKind::NamedValue)
            return nullptr;
        const auto& symbol = expr.as<NamedValueExpression>().symbol;
        if (symbol.kind == SymbolKind::Parameter)
            return &symbol.as<ParameterSymbol>().getValue();
        return symbol.kind == SymbolKind::EnumValue ? &symbol.as<EnumValueSymbol>().getValue() : nullptr;
    }

    static std::optional<SVInt> constant(const Expression& input) {
        const auto& expr = input.unwrapImplicitConversions();
        if (expr.kind == ExpressionKind::IntegerLiteral)
            return expr.as<IntegerLiteral>().getValue();
        if (const auto* value = named(expr); value && value->isInteger())
            return value->integer();
        return std::nullopt;
    }

    // Whether this is a constant outside the table, where its width and sign do not matter.
    static bool known(const Expression& input) {
        const auto& expr = input.unwrapImplicitConversions();
        auto value = constant(expr);
        if (expr.kind == ExpressionKind::UnbasedUnsizedIntegerLiteral)
            value = expr.as<UnbasedUnsizedIntegerLiteral>().getValue();
        require(!value || !value->hasUnknown(), "expected a known constant");
        return value.has_value();
    }

    static string literal(const Expression& input) {
        const auto value = constant(input);
        require(value.has_value(), "expected an integer constant");
        require(value->getBitWidth() <= 64 && !value->hasUnknown() && !value->isSigned(),
                "expected a known unsigned constant up to 64 bits");
        return std::to_string(value->getBitWidth()) + "'d" + std::to_string(value->as<uint64_t>().value());
    }

    const Symbol* signal(const Expression& expr) const {
        require(expr.kind == ExpressionKind::NamedValue, "expected a named signal");
        const auto* symbol = &expr.as<NamedValueExpression>().symbol;
        require(signals.contains(symbol), "reference outside the top module");
        return symbol;
    }

    const Symbol* reference(const Expression& expr) const {
        const auto* symbol = signal(expr);
        require(!targets.contains(symbol) || assigned.contains(symbol),
                "always_comb reads a signal before it assigns it");
        return symbol;
    }

    // A constant index of a named vector. Outside the declared range it reads X.
    int32_t index(const Expression& vector, const Expression& selector) const {
        reference(vector);
        // The simulator numbers the bits of an enum from zero. Require its base to do so too.
        const bool isEnum = vector.type->isEnum();
        const auto& type = isEnum ? vector.type->getCanonicalType().as<EnumType>().baseType.getCanonicalType()
                                  : vector.type->getCanonicalType();
        require(!isEnum || type.getFixedRange() == vector.type->getFixedRange(),
                "expected an enum with bits numbered down to zero");
        const auto value = constant(selector);
        require(type.isPackedArray() && type.getArrayElementType()->isScalar() && value,
                "expected a vector with constant indices");
        const auto bit = value->hasUnknown() ? std::nullopt : value->as<int32_t>();
        require(bit && *bit >= 0 && type.getFixedRange().containsPoint(*bit), "index outside the declared range");
        return *bit;
    }

    // Keep the index as written: the conditions are read inside the module,
    // where the declaration gives it its bit.
    string select(const ElementSelectExpression& expr) const {
        const auto bit = index(expr.value(), expr.selector());
        return string(reference(expr.value())->name) + "[" + std::to_string(bit) + "]";
    }

    string range(const RangeSelectExpression& expr) const {
        require(expr.getSelectionKind() == RangeSelectionKind::Simple, "expected a constant range");
        const auto left = index(expr.value(), expr.left());
        const auto right = index(expr.value(), expr.right());
        return string(reference(expr.value())->name) + "[" + std::to_string(left) + ":" + std::to_string(right) + "]";
    }

    static string_view reduction(UnaryOperator op) {
        switch (op) {
            case UnaryOperator::BitwiseAnd:
                return "&";
            case UnaryOperator::BitwiseOr:
                return "|";
            case UnaryOperator::BitwiseXor:
                return "^";
            case UnaryOperator::BitwiseNand:
                return "~&";
            case UnaryOperator::BitwiseNor:
                return "~|";
            case UnaryOperator::BitwiseXnor:
                return "~^";
            default:
                return {};
        }
    }

    static string_view comparison(BinaryOperator op) {
        switch (op) {
            case BinaryOperator::Equality:
                return " == ";
            case BinaryOperator::Inequality:
                return " != ";
            case BinaryOperator::LessThan:
                return " < ";
            case BinaryOperator::LessThanEqual:
                return " <= ";
            case BinaryOperator::GreaterThan:
                return " > ";
            case BinaryOperator::GreaterThanEqual:
                return " >= ";
            default:
                return {};
        }
    }

    static string_view bitwise(BinaryOperator op) {
        switch (op) {
            case BinaryOperator::BinaryAnd:
                return " & ";
            case BinaryOperator::BinaryOr:
                return " | ";
            case BinaryOperator::BinaryXor:
                return " ^ ";
            default:
                return {};
        }
    }

    // The width before the context widens it. slang widens a bitwise operator
    // itself, not only its operands, so its own type can hide a mismatch:
    // ~en == 2'd1 inverts two bits.
    static bitwidth_t width(const Expression& input) {
        const auto& expr = input.unwrapImplicitConversions();
        if (expr.kind == ExpressionKind::UnaryOp) {
            const auto& u = expr.as<UnaryExpression>();
            if (u.op == UnaryOperator::BitwiseNot)
                return width(u.operand());
        }
        if (expr.kind == ExpressionKind::BinaryOp) {
            const auto& b = expr.as<BinaryExpression>();
            if (!bitwise(b.op).empty())
                return std::max(width(b.left()), width(b.right()));
        }
        return expr.type->getBitWidth();
    }

    // A number beside another value, as wide as that value. This is for '0 and
    // '1, and for a number of 32 bits, as one without a size has, if it fits.
    // The wider context must not widen an operator on the other side: ~en == 0
    // inverts 32 bits.
    static std::optional<string> sized(const Expression& input, const Expression& other) {
        const auto& expr = input.unwrapImplicitConversions();
        auto number = constant(expr);
        if (expr.kind == ExpressionKind::UnbasedUnsizedIntegerLiteral)
            number = expr.as<UnbasedUnsizedIntegerLiteral>().getValue();
        else if (number && number->getBitWidth() != 32)
            return std::nullopt;
        const auto size = width(other);
        if (!number || number->hasUnknown() || (number->isSigned() && number->isNegative()) ||
            number->getActiveBits() > size ||
            other.unwrapImplicitConversions().type->getBitWidth() != size)
            return std::nullopt;
        number->setSigned(false);
        return std::to_string(size) + "'d" + std::to_string(number->as<uint64_t>().value());
    }

    string compare(const Expression& left, string_view op, const Expression& right) const {
        const auto first = sized(left, right);
        const auto second = sized(right, left);
        require(first || second || width(left) == width(right), "a comparison requires matching widths");
        return "(" + (first ? *first : expression(left)) + string(op) + (second ? *second : expression(right)) + ")";
    }

    string expression(const Expression& input) const {
        const auto& expr = input.unwrapImplicitConversions();
        using K = ExpressionKind;
        if (expr.kind == K::IntegerLiteral || named(expr))
            return literal(expr);
        if (expr.kind == K::NamedValue) {
            const auto* signal = reference(expr);
            require(signal != clockSymbol, "clock used as data");
            return string(signal->name);
        }
        if (expr.kind == K::ElementSelect)
            return select(expr.as<ElementSelectExpression>());
        if (expr.kind == K::RangeSelect)
            return range(expr.as<RangeSelectExpression>());
        if (expr.kind == K::UnaryOp) {
            const auto& u = expr.as<UnaryExpression>();
            if (u.op == UnaryOperator::LogicalNot)
                return "!(" + expression(u.operand()) + ")";
            if (u.op == UnaryOperator::BitwiseNot) {
                require(width(u.operand()) == 1, "bitwise operators require one-bit operands");
                return "~(" + expression(u.operand()) + ")";
            }
            if (const auto op = reduction(u.op); !op.empty())
                return string(op) + "(" + expression(u.operand()) + ")";
        }
        if (expr.kind == K::BinaryOp) {
            const auto& b = expr.as<BinaryExpression>();
            if (const auto op = comparison(b.op); !op.empty())
                return compare(b.left(), op, b.right());
            if (b.op == BinaryOperator::LogicalAnd || b.op == BinaryOperator::LogicalOr)
                return "(" + expression(b.left()) + (b.op == BinaryOperator::LogicalAnd ? " && " : " || ") +
                       expression(b.right()) + ")";
            if (const auto op = bitwise(b.op); !op.empty()) {
                require(width(b.left()) == 1 && width(b.right()) == 1,
                        "bitwise operators require one-bit operands");
                return "(" + expression(b.left()) + string(op) + expression(b.right()) + ")";
            }
        }
        throw std::runtime_error("unsupported expression in always_ff");
    }

    // The operators that make no X from known values, unlike a division by zero.
    static bool total(BinaryOperator op) {
        using O = BinaryOperator;
        switch (op) {
            case O::Add:
            case O::Subtract:
            case O::Multiply:
            case O::BinaryAnd:
            case O::BinaryOr:
            case O::BinaryXor:
            case O::BinaryXnor:
            case O::Equality:
            case O::Inequality:
            case O::GreaterThanEqual:
            case O::GreaterThan:
            case O::LessThanEqual:
            case O::LessThan:
            case O::LogicalAnd:
            case O::LogicalOr:
            case O::LogicalShiftLeft:
            case O::LogicalShiftRight:
            case O::ArithmeticShiftLeft:
            case O::ArithmeticShiftRight:
                return true;
            default:
                return false;
        }
    }

    // The right side of an assignment is not written to the table, so its
    // widths and signs do not matter. It must have no effect, no point that
    // needs a target, as ?: has in an always_ff, and no X that the two-state
    // proof would not see. An always_comb is not written at all.
    void value(const Expression& input, bool statement = true) const {
        const auto& expr = input.unwrapImplicitConversions();
        using K = ExpressionKind;
        if (known(expr))
            return;
        switch (expr.kind) {
            case K::NamedValue:
                expression(expr);
                return;
            case K::ElementSelect:
                select(expr.as<ElementSelectExpression>());
                return;
            case K::RangeSelect:
                range(expr.as<RangeSelectExpression>());
                return;
            case K::Conversion:
                require(expr.type->isIntegral(), "expected an integral cast");
                return value(expr.as<ConversionExpression>().operand(), statement);
            case K::Concatenation:
                for (const auto* operand : expr.as<ConcatenationExpression>().operands())
                    value(*operand, statement);
                return;
            case K::Replication: // The count is a constant.
                return value(expr.as<ReplicationExpression>().concat(), statement);
            case K::UnaryOp: {
                const auto& u = expr.as<UnaryExpression>();
                using O = UnaryOperator;
                require(u.op != O::Preincrement && u.op != O::Predecrement && u.op != O::Postincrement &&
                            u.op != O::Postdecrement, "expected an operator without an effect");
                return value(u.operand(), statement);
            }
            case K::BinaryOp: {
                const auto& b = expr.as<BinaryExpression>();
                require(total(b.op), "unsupported operator in an assignment");
                value(b.left(), statement);
                return value(b.right(), statement);
            }
            case K::ConditionalOp: {
                require(!statement, "the simulator counts the arms of ?: in a statement");
                const auto& c = expr.as<ConditionalExpression>();
                for (const auto& condition : c.conditions) {
                    require(!condition.pattern, "expected an ordinary ?:");
                    value(*condition.expr, statement);
                }
                value(c.left(), statement);
                return value(c.right(), statement);
            }
            default:
                throw std::runtime_error("unsupported expression in an assignment");
        }
    }

    static void ordinary(const CaseStatement& branch) {
        require(branch.condition == CaseStatementCondition::Normal && branch.check == UniquePriorityCheck::None &&
                    !branch.items.empty(), "expected an ordinary case with explicit items");
    }

    static const Expression& ordinary(const ConditionalStatement& branch) {
        require(branch.conditions.size() == 1 && !branch.conditions[0].pattern &&
                    branch.check == UniquePriorityCheck::None, "expected an ordinary if");
        return *branch.conditions[0].expr;
    }

    static const Statement& plain(const BlockStatement& block) {
        require(block.blockKind == StatementBlockKind::Sequential && !block.blockSymbol,
                "expected an unnamed sequential block");
        return block.body;
    }

    void cases(const CaseStatement& branch, const string& guard, SourceLocation loc) {
        ordinary(branch);
        const auto& selector = branch.expr.unwrapImplicitConversions();
        const string name = expression(selector);
        std::set<string> values;
        string any;
        size_t index = 0;
        for (const auto& item : branch.items) {
            require(item.expressions.size() == 1, "expected one literal per case item");
            const auto& expr = item.expressions.front()->unwrapImplicitConversions();
            const auto number = sized(expr, selector);
            require(number || width(expr) == width(selector), "case item width mismatch");
            const auto value = number ? *number : literal(expr);
            require(values.insert(value).second, "duplicate case item");
            const auto match = "(" + name + " == " + value + ")";
            if (!any.empty())
                any += " || ";
            any += match;
            const auto condition = "(" + guard + ") && " + match;
            const auto id = point(loc, condition, std::to_string(index), "", index);
            statement(*item.stmt, condition, id);
            ++index;
        }
        // kirimasim records the no-match arm even without a written default.
        const auto fallback = "(" + guard + ") && !(" + any + ")";
        const auto id = point(loc, fallback, "default", "", index);
        if (branch.defaultCase)
            statement(*branch.defaultCase, fallback, id);
    }

    void statement(const Statement& stmt, const string& guard, const string& parent) {
        using K = StatementKind;
        if (stmt.kind == K::List) {
            for (auto* child : stmt.as<StatementList>().list)
                statement(*child, guard, parent);
            return;
        }
        if (stmt.kind == K::Block)
            return statement(plain(stmt.as<BlockStatement>()), guard, parent);
        if (stmt.kind == K::Empty)
            return;
        auto loc = stmt.sourceRange.start();
        point(loc, guard, "", parent);
        if (stmt.kind == K::ExpressionStatement) {
            const auto& expr = stmt.as<ExpressionStatement>().expr;
            require(expr.kind == ExpressionKind::Assignment, "expected a nonblocking assignment");
            const auto& a = expr.as<AssignmentExpression>();
            require(a.isNonBlocking() && !a.timingControl && !a.isCompound(),
                    "expected an undelayed nonblocking assignment");
            const auto* target = signal(a.left());
            require(!inputs.contains(target), "cannot assign an input");
            require(!driven.contains(target), "expected one driver of an assigned signal");
            value(a.right());
            return;
        }
        if (stmt.kind == K::Case)
            return cases(stmt.as<CaseStatement>(), guard, loc);
        require(stmt.kind == K::Conditional, "expected an if, case or nonblocking assignment");
        const auto& branch = stmt.as<ConditionalStatement>();
        const string decision = expression(ordinary(branch));
        const auto yes = "(" + guard + ") && (" + decision + ")";
        const auto no = "(" + guard + ") && !(" + decision + ")";
        const auto thenId = point(loc, yes, "true");
        const auto elseId = point(loc, no, "false", "", 1);
        statement(branch.ifTrue, yes, thenId);
        if (branch.ifFalse)
            statement(*branch.ifFalse, no, elseId);
    }

    void process(const ProceduralBlockSymbol& proc) {
        const auto& body = proc.getBody();
        require(proc.procedureKind == ProceduralBlockKind::AlwaysFF && body.kind == StatementKind::Timed,
                "expected always_ff with one event");
        const auto& timed = body.as<TimedStatement>();
        require(timed.timing.kind == TimingControlKind::SignalEvent, "expected one clock event");
        const auto& event = timed.timing.as<SignalEventControl>();
        require(event.edge == EdgeKind::PosEdge && !event.iffCondition && reference(event.expr) == clockSymbol,
                "expected posedge of the requested clock");
        statement(timed.stmt, "1'b1", "");
    }

    // The one driver of a signal that is a function of others.
    void drive(const Symbol* target) {
        require(!inputs.contains(target), "cannot assign an input");
        require(driven.insert(target).second && !target->as<ValueSymbol>().getInitializer(),
                "expected one driver of an assigned signal");
    }

    // What a value depends on, through the values assigned before it on this path.
    void read(const Expression& expr, Symbols& from) const {
        expr.visit(makeVisitor([&](auto&, const NamedValueExpression& named) {
            const auto earlier = assigned.find(&named.symbol);
            if (earlier == assigned.end())
                from.insert(&named.symbol);
            else
                from.insert(earlier->second.begin(), earlier->second.end());
        }));
    }

    // Follow every path. A signal that one of them leaves unassigned is a latch.
    void combinational(const Statement& stmt, Symbols from) {
        using K = StatementKind;
        if (stmt.kind == K::Empty)
            return;
        if (stmt.kind == K::List) {
            for (auto* child : stmt.as<StatementList>().list)
                combinational(*child, from);
            return;
        }
        if (stmt.kind == K::Block)
            return combinational(plain(stmt.as<BlockStatement>()), std::move(from));
        if (stmt.kind == K::ExpressionStatement) {
            const auto& expr = stmt.as<ExpressionStatement>().expr;
            require(expr.kind == ExpressionKind::Assignment, "expected a blocking assignment");
            const auto& a = expr.as<AssignmentExpression>();
            require(a.isBlocking() && !a.timingControl && !a.isCompound(), "expected an undelayed blocking assignment");
            value(a.right(), false);
            read(a.right(), from);
            assigned[signal(a.left())] = std::move(from);
            return;
        }
        const auto decide = [&](const Expression& expr) {
            value(expr, false);
            read(expr, from);
        };
        std::vector<const Statement*> arms;
        if (stmt.kind == K::Conditional) {
            const auto& branch = stmt.as<ConditionalStatement>();
            decide(ordinary(branch));
            arms = {&branch.ifTrue, branch.ifFalse};
        }
        else {
            require(stmt.kind == K::Case, "expected an if, case or blocking assignment");
            const auto& branch = stmt.as<CaseStatement>();
            ordinary(branch);
            decide(branch.expr);
            for (const auto& item : branch.items) {
                for (const auto* expr : item.expressions)
                    decide(*expr);
                arms.push_back(item.stmt);
            }
            arms.push_back(branch.defaultCase); // X matches no item, whatever the items are.
        }
        const auto before = assigned;
        std::optional<Sources> after; // Only what every arm has assigned.
        for (const auto* arm : arms) {
            assigned = before;
            if (arm)
                combinational(*arm, from);
            if (after)
                std::erase_if(*after, [&](const auto& entry) { return !assigned.contains(entry.first); });
            else
                after = assigned;
            for (auto& [target, all] : *after)
                all.insert(assigned.at(target).begin(), assigned.at(target).end());
        }
        assigned = std::move(*after);
    }

    // kirimasim counts these statements each time a value changes, not once
    // per clock, so they have no target. The conditions can read the result.
    void combinational(const ProceduralBlockSymbol& proc) {
        const auto& body = proc.getBody();
        body.visit(makeVisitor([&](auto&, const AssignmentExpression& a) { targets.insert(signal(a.left())); }));
        for (const auto* target : targets)
            drive(target);
        combinational(body, {});
        require(assigned.size() == targets.size(), "always_comb does not assign a signal on every path");
        sources.merge(assigned);
        targets.clear();
        assigned.clear();
    }

    // A checker can simplify a loop away while the simulator keeps its first
    // X: with a = b ^ b ^ en and b = a, it finds a == en.
    void acyclic() {
        while (!sources.empty())
            require(std::erase_if(sources, [&](const auto& entry) {
                        return std::ranges::none_of(entry.second, [&](auto* from) { return sources.contains(from); });
                    }) != 0, "combinational loop");
    }

    // kirimasim measures nothing here, but the conditions can read the target.
    void assign(const ContinuousAssignSymbol& symbol) {
        const auto [strength0, strength1] = symbol.getDriveStrength();
        const auto& expr = symbol.getAssignment();
        require(!symbol.getDelay() && !strength0 && !strength1 && expr.kind == ExpressionKind::Assignment,
                "expected an assign without delay or strength");
        const auto& a = expr.as<AssignmentExpression>();
        const auto* target = signal(a.left());
        // Another net type, or a second driver, can give the target another value or X.
        require(target->kind == SymbolKind::Variable ||
                    target->as<NetSymbol>().netType.netKind == NetType::Wire, "expected a wire or a variable");
        drive(target);
        value(a.right(), false);
        read(a.right(), sources[target]);
    }

    void declare(const Symbol& symbol) {
        using K = SymbolKind;
        if (symbol.kind == K::ProceduralBlock || symbol.kind == K::ContinuousAssign)
            return;
        identifier(symbol.name);
        if (symbol.kind == K::Parameter) {
            require(symbol.as<ParameterSymbol>().isLocalParam(), "parameters are not supported, only localparams");
            return;
        }
        if (symbol.kind == K::Port) {
            const auto& port = symbol.as<PortSymbol>();
            require(port.internalSymbol && port.internalSymbol->name == port.name &&
                        (port.direction == ArgumentDirection::In || port.direction == ArgumentDirection::Out),
                    "expected a simple input or output");
            if (port.direction == ArgumentDirection::In) {
                inputs.insert(port.internalSymbol);
                if (port.name == clock)
                    clockSymbol = port.internalSymbol;
            }
            return;
        }
        // The names of an enum, and types. The signals below are checked whatever the name of their type.
        if (symbol.kind == K::TypeAlias ||
            (symbol.kind == K::TransparentMember &&
             symbol.as<TransparentMemberSymbol>().wrapped.kind == K::EnumValue))
            return;
        require(symbol.kind == K::Variable || symbol.kind == K::Net, "unsupported module member");
        const auto& signal = symbol.as<ValueSymbol>();
        const auto& type = signal.getType();
        // A replay drives the inputs from plain vectors, which an enum does not take.
        require(!type.isEnum() || !inputs.contains(&symbol), "inputs of an enum type are not supported");
        require((type.isScalar() || type.isPackedArray() || type.isEnum()) && type.isFourState() && !type.isSigned() &&
                    type.getBitWidth() <= 64, "expected unsigned four-state signals up to 64 bits");
        if (symbol.name == clock)
            require(type.isScalar(), "expected a scalar clock");
        if (const auto* init = signal.getInitializer()) {
            require(symbol.kind == K::Variable, "net initializer is not supported");
            require(known(*init), "expected a constant initial value");
        }
        signals.insert(&symbol);
    }

public:
    Producer(const SourceManager& source, string_view clock) : source(source), clock(clock) {}

    void generate(const InstanceSymbol& instance, string_view text) {
        for (const auto& member : instance.body.members())
            declare(member);
        require(clockSymbol, "missing clock input");
        json.startObject();
        field("schema", "kirimasim-unr.targets/1");
        json.writeProperty("generator");
        json.startObject();
        field("name", "unr-targets");
        field("version", "0.1/" GENERATOR_HASH "/slang-pin-" SLANG_PIN "/" + VersionInfo::getVersionString());
        json.endObject();
        field("definitions", "code-1");
        field("top", instance.name);
        field("clock", clock);
        field("source_sha256", digest(text));
        json.writeProperty("targets");
        json.startArray();
        for (const auto& member : instance.body.members())
            if (member.kind == SymbolKind::ContinuousAssign)
                assign(member.as<ContinuousAssignSymbol>());
        const auto processes = instance.body.membersOfType<ProceduralBlockSymbol>();
        const auto isComb = [](const auto& p) { return p.procedureKind == ProceduralBlockKind::AlwaysComb; };
        for (const auto& proc : processes)
            if (isComb(proc))
                combinational(proc);
        acyclic();
        for (const auto& proc : processes)
            if (!isComb(proc))
                process(proc);
        require(count, "no executable statements");
        json.endArray();
        json.endObject();
        std::cout << json.view() << '\n';
        require(std::cout.good(), "cannot write the table");
    }
};
} // namespace

int main(int argc, char** argv) try {
    require(argc == 4, "usage: unr-targets TOP CLOCK DUT.sv");
    identifier(argv[1]);
    identifier(argv[2]);
    std::ifstream input(argv[3], std::ios::binary);
    std::ostringstream buffer;
    buffer << input.rdbuf();
    require(input && buffer && !input.bad(), "cannot read DUT");
    const auto text = buffer.str();
    require(!text.contains('`') && !text.contains('\0') && !text.contains('\\'),
            "directives, macros, NUL and escaped identifiers are unsupported");
    SourceManager source;
    Compilation compilation;
    compilation.addSyntaxTree(syntax::SyntaxTree::fromText(text, source));
    const auto& root = compilation.getRoot();
    compilation.getAllDiagnostics();
    require(!compilation.hasIssuedErrors() && !compilation.hasFatalErrors(), "slang rejected the DUT");
    require(root.topInstances.size() == 1 && root.topInstances[0]->name == argv[1],
            "expected exactly the requested top");
    Producer(source, argv[2]).generate(*root.topInstances[0], text);
    return 0;
} catch (const std::exception& error) {
    std::cerr << "unr-targets: " << error.what() << '\n';
    return 2;
}

// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
#include <kirimasim/analysis/tables.h>
#include <slang/ast/Compilation.h>
#include <slang/syntax/SyntaxTree.h>
#include <slang/ast/TimingControl.h>
#include <slang/ast/expressions/AssignmentExpressions.h>
#include <slang/ast/expressions/LiteralExpressions.h>
#include <slang/ast/expressions/MiscExpressions.h>
#include <slang/ast/expressions/OperatorExpressions.h>
#include <slang/ast/expressions/SelectExpressions.h>
#include <slang/ast/statements/ConditionalStatements.h>
#include <slang/ast/statements/MiscStatements.h>
#include <slang/ast/symbols/BlockSymbols.h>
#include <slang/ast/symbols/CompilationUnitSymbols.h>
#include <slang/ast/symbols/InstanceSymbols.h>
#include <slang/ast/symbols/PortSymbols.h>
#include <slang/ast/symbols/VariableSymbols.h>
#include <slang/ast/types/Type.h>
#include <slang/text/Json.h>
#include <slang/text/SourceManager.h>
#include <slang/util/VersionInfo.h>

#include <algorithm>
#include <fstream>
#include <iostream>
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

    static string literal(const Expression& input) {
        const auto& expr = input.unwrapImplicitConversions();
        require(expr.kind == ExpressionKind::IntegerLiteral, "expected an integer constant");
        const auto value = expr.as<IntegerLiteral>().getValue();
        require(value.getBitWidth() <= 64 && !value.hasUnknown() && !value.isSigned(),
                "expected a known unsigned constant up to 64 bits");
        return std::to_string(value.getBitWidth()) + "'d" + std::to_string(value.as<uint64_t>().value());
    }

    const Symbol* reference(const Expression& expr) const {
        require(expr.kind == ExpressionKind::NamedValue, "expected a named signal");
        const auto* symbol = &expr.as<NamedValueExpression>().symbol;
        require(signals.contains(symbol), "reference outside the top module");
        return symbol;
    }

    // One bit of a named signal. Keep the index as written: the conditions are
    // read inside the module, where the declaration gives it its bit.
    string select(const ElementSelectExpression& expr) const {
        const auto* signal = reference(expr.value());
        const auto& type = expr.value().type->getCanonicalType();
        const auto& index = expr.selector().unwrapImplicitConversions();
        require(type.isPackedArray() && type.getArrayElementType()->isScalar() &&
                    index.kind == ExpressionKind::IntegerLiteral,
                "expected one bit at a constant index");
        const auto value = index.as<IntegerLiteral>().getValue();
        const auto bit = value.hasUnknown() ? std::nullopt : value.as<int32_t>();
        require(bit && *bit >= 0 && type.getFixedRange().containsPoint(*bit), "index outside the declared range");
        return string(signal->name) + "[" + std::to_string(*bit) + "]";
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

    string expression(const Expression& input) const {
        const auto& expr = input.unwrapImplicitConversions();
        using K = ExpressionKind;
        if (expr.kind == K::NamedValue) {
            const auto* signal = reference(expr);
            require(signal != clockSymbol, "clock used as data");
            return string(signal->name);
        }
        if (expr.kind == K::IntegerLiteral)
            return literal(expr);
        if (expr.kind == K::ElementSelect)
            return select(expr.as<ElementSelectExpression>());
        if (expr.kind == K::UnaryOp) {
            const auto& u = expr.as<UnaryExpression>();
            if (u.op == UnaryOperator::LogicalNot)
                return "!(" + expression(u.operand()) + ")";
            if (u.op == UnaryOperator::BitwiseNot) {
                require(width(u.operand()) == 1, "bitwise operators require one-bit operands");
                return "~(" + expression(u.operand()) + ")";
            }
        }
        if (expr.kind == K::BinaryOp) {
            const auto& b = expr.as<BinaryExpression>();
            if (b.op == BinaryOperator::Equality || b.op == BinaryOperator::Inequality) {
                require(width(b.left()) == width(b.right()), "equality requires matching widths");
                return "(" + expression(b.left()) + (b.op == BinaryOperator::Equality ? " == " : " != ") +
                       expression(b.right()) + ")";
            }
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

    // The right side of an assignment is not written to the table. It must only
    // have no effect and no point of its own, as ?: has, so widths and signs
    // do not matter in a sum.
    void value(const Expression& input) const {
        const auto& expr = input.unwrapImplicitConversions();
        if (expr.kind == ExpressionKind::BinaryOp) {
            const auto& b = expr.as<BinaryExpression>();
            if (b.op == BinaryOperator::Add || b.op == BinaryOperator::Subtract) {
                value(b.left());
                value(b.right());
                return;
            }
        }
        if (expr.kind == ExpressionKind::IntegerLiteral) {
            require(!expr.as<IntegerLiteral>().getValue().hasUnknown(), "expected a known constant");
            return;
        }
        expression(expr);
    }

    void cases(const CaseStatement& branch, const string& guard, SourceLocation loc) {
        require(branch.condition == CaseStatementCondition::Normal && branch.check == UniquePriorityCheck::None &&
                    !branch.items.empty(), "expected an ordinary case with explicit items");
        const auto& selector = branch.expr.unwrapImplicitConversions();
        const string name = expression(selector);
        std::set<string> values;
        string any;
        size_t index = 0;
        for (const auto& item : branch.items) {
            require(item.expressions.size() == 1, "expected one literal per case item");
            const auto& expr = item.expressions.front()->unwrapImplicitConversions();
            require(width(expr) == width(selector), "case item width mismatch");
            const auto value = literal(expr);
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
        if (stmt.kind == K::Block) {
            const auto& block = stmt.as<BlockStatement>();
            require(block.blockKind == StatementBlockKind::Sequential && !block.blockSymbol,
                    "expected an unnamed sequential block");
            statement(block.body, guard, parent);
            return;
        }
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
            require(!inputs.contains(reference(a.left())), "cannot assign an input");
            value(a.right());
            return;
        }
        if (stmt.kind == K::Case)
            return cases(stmt.as<CaseStatement>(), guard, loc);
        require(stmt.kind == K::Conditional, "expected an if, case or nonblocking assignment");
        const auto& branch = stmt.as<ConditionalStatement>();
        require(branch.conditions.size() == 1 && !branch.conditions[0].pattern &&
                    branch.check == UniquePriorityCheck::None, "expected an ordinary if");
        const string decision = expression(*branch.conditions[0].expr);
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

    void declare(const Symbol& symbol) {
        using K = SymbolKind;
        if (symbol.kind == K::ProceduralBlock)
            return;
        identifier(symbol.name);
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
        require(symbol.kind == K::Variable || symbol.kind == K::Net, "unsupported module member");
        const auto& signal = symbol.as<ValueSymbol>();
        const auto& type = signal.getType();
        require((type.isScalar() || type.isPackedArray()) && type.isFourState() && !type.isSigned() &&
                    type.getBitWidth() <= 64, "expected unsigned four-state signals up to 64 bits");
        if (symbol.name == clock)
            require(type.isScalar(), "expected a scalar clock");
        if (const auto* init = signal.getInitializer()) {
            require(symbol.kind == K::Variable, "net initializer is not supported");
            literal(*init);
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
            if (member.kind == SymbolKind::ProceduralBlock)
                process(member.as<ProceduralBlockSymbol>());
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

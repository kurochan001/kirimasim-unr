module branch_demo(input logic clk, en);
  logic q = 0, a = 0, b = 0, c = 0, d = 0, e = 0;
  always_ff @(posedge clk) begin
    q <= en;
    if (en) a <= 1'b1;
    if (!en) b <= 1'b1;
    if (q) c <= 1'b1;
    if (en && !en) d <= 1'b1; if (q && !q) e <= 1'b1;
  end
endmodule

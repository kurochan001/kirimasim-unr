module xgap(input logic clk, en);
  logic [1:0] s;
  logic [1:0] t = 2'b00;
  logic flag = 1'b0;
  always_ff @(posedge clk) begin
    s <= s;
    if (en) t <= s;
    case (t)
      2'b00, 2'b01, 2'b10, 2'b11: ;
      default: flag <= 1'b1;
    endcase
  end
  c_flag: cover property (@(posedge clk) flag);
endmodule
